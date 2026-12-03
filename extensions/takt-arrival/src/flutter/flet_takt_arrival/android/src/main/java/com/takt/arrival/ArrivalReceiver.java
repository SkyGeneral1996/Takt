package com.takt.arrival;

import android.content.*;
import com.google.android.gms.location.GeofencingEvent;

public class ArrivalReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        try {
            GeofencingEvent event = GeofencingEvent.fromIntent(intent);
            if (event == null) return;
            if (event.hasError()) {
                ArrivalEngine.prefs(context).edit().remove("registered")
                    .putString("error", "Geofence error: " + event.getErrorCode()).apply();
                return;
            }
            ArrivalEngine.deliver(context, event);
        } catch (Exception e) {
            ArrivalEngine.prefs(context).edit().putString("error", e.toString()).apply();
        }
    }
}
