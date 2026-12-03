package com.takt.arrival;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Build;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;
import com.google.android.gms.location.*;
import com.google.android.gms.tasks.Task;
import org.json.*;
import java.time.Instant;
import java.util.*;

/** Durable rules and OS-owned DWELL events. No Python process or Dart isolate required. */
public final class ArrivalEngine {
    static final String CHANNEL = "takt_arrival";
    static final Object LOCK = new Object();
    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("takt_arrival_v1", Context.MODE_PRIVATE);
    }
    static boolean granted(Context c, String p) {
        return ContextCompat.checkSelfPermission(c, p) == PackageManager.PERMISSION_GRANTED;
    }
    static boolean ready(Context c) {
        return prefs(c).getBoolean("enabled", false)
            && granted(c, Manifest.permission.ACCESS_FINE_LOCATION)
            && (Build.VERSION.SDK_INT < 29 || granted(c, Manifest.permission.ACCESS_BACKGROUND_LOCATION))
            && (Build.VERSION.SDK_INT < 33 || granted(c, Manifest.permission.POST_NOTIFICATIONS));
    }
    static JSONArray rules(Context c) throws JSONException {
        return new JSONArray(prefs(c).getString("rules", "[]"));
    }
    static long notBefore(JSONObject rule) {
        String s = rule.optString("not_before", "");
        if (s.isEmpty() || s.equals("null")) return 0;
        return Instant.parse(s).toEpochMilli();
    }
    static String id(JSONObject r) throws JSONException { return "takt:" + r.getString("key"); }
    static PendingIntent events(Context c) {
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        // GeofencingClient adds its event payload to the intent.
        if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
        return PendingIntent.getBroadcast(c, 7101, new Intent(c, ArrivalReceiver.class), flags);
    }
    static PendingIntent wake(Context c) {
        return PendingIntent.getBroadcast(c, 7102,
            new Intent(c, RestoreReceiver.class).setAction("com.takt.arrival.RECONCILE"),
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
    static void channel(Context c) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL,
                "Задачи по прибытию", NotificationManager.IMPORTANCE_HIGH);
            c.getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
    }
    static Map<String, Object> status(Context c) {
        Map<String, Object> s = new HashMap<>();
        s.put("enabled", prefs(c).getBoolean("enabled", false));
        s.put("fine_location", granted(c, Manifest.permission.ACCESS_FINE_LOCATION));
        s.put("background_location", Build.VERSION.SDK_INT < 29 || granted(c, Manifest.permission.ACCESS_BACKGROUND_LOCATION));
        s.put("notifications", NotificationManagerCompat.from(c).areNotificationsEnabled());
        s.put("ready", ready(c));
        s.put("error", prefs(c).getString("error", ""));
        return s;
    }

    /** Reconcile only after successful native calls; repeated syncs do not reset dwell. */
    static Task<Void> reconcile(Context c, boolean force) throws JSONException {
        if (!ready(c)) {
            c.getSystemService(AlarmManager.class).cancel(wake(c));
            boolean hadFences = !prefs(c).getString("registered", "").isEmpty();
            prefs(c).edit().remove("registered").putString("error", "").apply();
            if (!hadFences) return com.google.android.gms.tasks.Tasks.forResult(null);
            // Permission revocation itself removes OS fences. Do not block the
            // user's off switch on a permission which has already been revoked.
            return LocationServices.getGeofencingClient(c).removeGeofences(events(c))
                .continueWith(t -> null);
        }
        JSONArray all = rules(c);
        List<Geofence> fences = new ArrayList<>();
        List<String> wanted = new ArrayList<>();
        long now = System.currentTimeMillis(), next = Long.MAX_VALUE;
        if (ready(c)) for (int i = 0; i < all.length(); i++) {
            JSONObject r = all.getJSONObject(i);
            if (prefs(c).getBoolean("sent:" + r.getString("key"), false)) continue;
            long start = notBefore(r);
            if (start > now) { next = Math.min(next, start); continue; }
            String signature = id(r) + ":" + r.getDouble("latitude") + ":"
                + r.getDouble("longitude") + ":" + r.getInt("radius_m");
            wanted.add(signature);
            fences.add(new Geofence.Builder().setRequestId(id(r))
                .setCircularRegion(r.getDouble("latitude"), r.getDouble("longitude"), (float)r.getInt("radius_m"))
                .setExpirationDuration(Geofence.NEVER_EXPIRE)
                .setTransitionTypes(Geofence.GEOFENCE_TRANSITION_DWELL)
                .setLoiteringDelay(r.getInt("delay_minutes") * 60000)
                .setNotificationResponsiveness(60000).build());
        }
        if (fences.size() > 100) throw new IllegalArgumentException("Android поддерживает до 100 активных геонапоминаний");
        AlarmManager alarms = c.getSystemService(AlarmManager.class);
        alarms.cancel(wake(c));
        if (next != Long.MAX_VALUE) alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next, wake(c));
        String signature = wanted.toString();
        if (!force && signature.equals(prefs(c).getString("registered", "")))
            return com.google.android.gms.tasks.Tasks.forResult(null);
        GeofencingClient client = LocationServices.getGeofencingClient(c);
        return client.removeGeofences(events(c)).continueWithTask(removed -> {
            if (!removed.isSuccessful()) throw Objects.requireNonNull(removed.getException());
            if (fences.isEmpty()) return com.google.android.gms.tasks.Tasks.forResult(null);
            GeofencingRequest request = new GeofencingRequest.Builder()
                .setInitialTrigger(GeofencingRequest.INITIAL_TRIGGER_DWELL)
                .addGeofences(fences).build();
            return client.addGeofences(request, events(c));
        }).addOnSuccessListener(v -> prefs(c).edit().putString("registered", signature).putString("error", "").apply())
          .addOnFailureListener(e -> prefs(c).edit().remove("registered").putString("error", e.toString()).apply());
    }

    static void deliver(Context c, GeofencingEvent event) throws JSONException {
        synchronized (LOCK) {
            if (!ready(c) || event.getGeofenceTransition() != Geofence.GEOFENCE_TRANSITION_DWELL) return;
            if (!NotificationManagerCompat.from(c).areNotificationsEnabled()) return;
            channel(c);
            if (Build.VERSION.SDK_INT >= 26 && c.getSystemService(NotificationManager.class)
                    .getNotificationChannel(CHANNEL).getImportance() == NotificationManager.IMPORTANCE_NONE) return;
            Set<String> ids = new HashSet<>();
            if (event.getTriggeringGeofences() != null)
                for (Geofence f : event.getTriggeringGeofences()) ids.add(f.getRequestId());
            JSONArray all = rules(c);
            for (int i = 0; i < all.length(); i++) {
                JSONObject r = all.getJSONObject(i);
                String key = r.getString("key");
                if (!ids.contains(id(r)) || prefs(c).getBoolean("sent:" + key, false)
                    || notBefore(r) > System.currentTimeMillis()) continue;
                Intent launch = c.getPackageManager().getLaunchIntentForPackage(c.getPackageName());
                NotificationCompat.Builder n = new NotificationCompat.Builder(c, CHANNEL)
                    .setSmallIcon(c.getApplicationInfo().icon)
                    .setContentTitle(r.getString("title"))
                    .setContentText("Вы прибыли: " + r.getString("place_name"))
                    .setStyle(new NotificationCompat.BigTextStyle().bigText(r.getString("title")
                        + "\nВы прибыли: " + r.getString("place_name")))
                    .setPriority(NotificationCompat.PRIORITY_HIGH).setAutoCancel(true).setOnlyAlertOnce(true);
                if (launch != null) n.setContentIntent(PendingIntent.getActivity(c,
                    key.hashCode() & 0x7fffffff, launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
                NotificationManagerCompat.from(c).notify(key.hashCode() & 0x7fffffff, n.build());
                // Stable OS notification ID also prevents duplicates after a crash before this commit.
                prefs(c).edit().putBoolean("sent:" + key, true).commit();
            }
        }
    }
}
