package com.takt.arrival;

import android.Manifest;
import android.app.Activity;
import android.content.*;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import com.google.android.gms.location.*;
import com.google.android.gms.tasks.CancellationTokenSource;
import io.flutter.embedding.engine.plugins.FlutterPlugin;
import io.flutter.embedding.engine.plugins.activity.*;
import io.flutter.plugin.common.*;
import org.json.*;
import java.util.*;

public class TaktArrivalPlugin implements FlutterPlugin, MethodChannel.MethodCallHandler,
        ActivityAware, PluginRegistry.RequestPermissionsResultListener {
    private Context context;
    private Activity activity;
    private ActivityPluginBinding binding;
    private MethodChannel channel;
    private MethodChannel.Result permissionResult;
    private boolean firstConfigure = true;
    private static final int REQUEST = 7310;

    @Override public void onAttachedToEngine(FlutterPluginBinding b) {
        context = b.getApplicationContext();
        channel = new MethodChannel(b.getBinaryMessenger(), "com.takt/arrival");
        channel.setMethodCallHandler(this);
        ArrivalEngine.channel(context);
    }
    @Override public void onDetachedFromEngine(FlutterPluginBinding b) { channel.setMethodCallHandler(null); }
    @Override public void onAttachedToActivity(ActivityPluginBinding b) {
        binding = b; activity = b.getActivity(); b.addRequestPermissionsResultListener(this);
    }
    @Override public void onReattachedToActivityForConfigChanges(ActivityPluginBinding b) { onAttachedToActivity(b); }
    @Override public void onDetachedFromActivityForConfigChanges() { onDetachedFromActivity(); }
    @Override public void onDetachedFromActivity() {
        if (binding != null) binding.removeRequestPermissionsResultListener(this);
        if (permissionResult != null) {
            permissionResult.error("detached", "Повторите включение напоминаний", null);
            permissionResult = null;
        }
        binding = null; activity = null;
    }
    private void appSettings() {
        Intent intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.parse("package:" + context.getPackageName()));
        activity.startActivity(intent);
    }
    private void enable(MethodChannel.Result result) {
        if (permissionResult != null) { result.error("busy", "Запрос разрешения уже открыт", null); return; }
        ArrivalEngine.prefs(context).edit().putBoolean("enabled", true).apply();
        List<String> permissions = new ArrayList<>();
        if (!ArrivalEngine.granted(context, Manifest.permission.ACCESS_FINE_LOCATION)) {
            permissions.add(Manifest.permission.ACCESS_FINE_LOCATION);
            permissions.add(Manifest.permission.ACCESS_COARSE_LOCATION);
        } else if (Build.VERSION.SDK_INT >= 33 && !ArrivalEngine.granted(context, Manifest.permission.POST_NOTIFICATIONS)) {
            permissions.add(Manifest.permission.POST_NOTIFICATIONS);
        } else if (Build.VERSION.SDK_INT >= 29 && !ArrivalEngine.granted(context, Manifest.permission.ACCESS_BACKGROUND_LOCATION)) {
            if (Build.VERSION.SDK_INT == 29) permissions.add(Manifest.permission.ACCESS_BACKGROUND_LOCATION);
            else { appSettings(); result.success(ArrivalEngine.status(context)); return; }
        }
        if (!permissions.isEmpty()) {
            permissionResult = result;
            activity.requestPermissions(permissions.toArray(new String[0]), REQUEST);
        } else result.success(ArrivalEngine.status(context));
    }
    @Override public boolean onRequestPermissionsResult(int code, String[] p, int[] grants) {
        if (code != REQUEST || permissionResult == null) return false;
        MethodChannel.Result r = permissionResult; permissionResult = null;
        r.success(ArrivalEngine.status(context));
        return true;
    }
    @Override public void onMethodCall(MethodCall call, MethodChannel.Result result) {
        try {
            switch (call.method) {
                case "status": result.success(ArrivalEngine.status(context)); break;
                case "settings":
                    if (activity == null) throw new IllegalStateException("Откройте приложение");
                    appSettings(); result.success(true); break;
                case "enable":
                    if (activity == null) throw new IllegalStateException("Откройте приложение");
                    enable(result); break;
                case "configure":
                    Object raw = call.argument("rules");
                    if (!(raw instanceof List)) throw new IllegalArgumentException("Повреждённые правила");
                    JSONArray rules = new JSONArray((List<?>)raw);
                    // Fail before replacing the current valid configuration.
                    for (int i = 0; i < rules.length(); i++) {
                        JSONObject r = rules.getJSONObject(i);
                        if (r.getString("key").length() != 64 || r.getInt("delay_minutes") < 1
                            || r.getInt("delay_minutes") > 1440 || r.getDouble("radius_m") < 100
                            || Math.abs(r.getDouble("latitude")) > 90 || Math.abs(r.getDouble("longitude")) > 180)
                            throw new IllegalArgumentException("Некорректная геозона");
                        ArrivalEngine.notBefore(r);
                    }
                    synchronized (ArrivalEngine.LOCK) {
                        ArrivalEngine.prefs(context).edit().putString("rules", rules.toString()).commit();
                    }
                    // A permission revocation can remove OS geofences while the
                    // app is stopped. Re-establish them once per native session.
                    boolean force = firstConfigure;
                    firstConfigure = false;
                    ArrivalEngine.reconcile(context, force)
                        .addOnSuccessListener(v -> result.success(ArrivalEngine.status(context)))
                        .addOnFailureListener(e -> result.error("geofences", e.toString(), null));
                    break;
                case "disable":
                    ArrivalEngine.prefs(context).edit().putBoolean("enabled", false).apply();
                    ArrivalEngine.reconcile(context, true)
                        .addOnSuccessListener(v -> result.success(ArrivalEngine.status(context)))
                        .addOnFailureListener(e -> result.error("geofences", e.toString(), null));
                    break;
                case "position":
                    if (!ArrivalEngine.granted(context, Manifest.permission.ACCESS_FINE_LOCATION))
                        throw new SecurityException("Сначала разрешите точное местоположение");
                    CancellationTokenSource cancellation = new CancellationTokenSource();
                    new android.os.Handler(android.os.Looper.getMainLooper())
                        .postDelayed(cancellation::cancel, 30000);
                    LocationServices.getFusedLocationProviderClient(context)
                        .getCurrentLocation(Priority.PRIORITY_HIGH_ACCURACY, cancellation.getToken())
                        .addOnSuccessListener(p -> {
                            if (p == null) { result.error("location", "Не удалось определить место. Включите геолокацию", null); return; }
                            Map<String,Object> value = new HashMap<>();
                            value.put("latitude", p.getLatitude()); value.put("longitude", p.getLongitude());
                            value.put("accuracy", (double)p.getAccuracy()); result.success(value);
                        }).addOnFailureListener(e -> result.error("location", e.toString(), null));
                    break;
                default: result.notImplemented();
            }
        } catch (Exception e) { result.error("arrival", e.toString(), null); }
    }
}
