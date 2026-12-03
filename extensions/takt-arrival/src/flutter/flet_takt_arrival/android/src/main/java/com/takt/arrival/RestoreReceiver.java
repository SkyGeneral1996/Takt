package com.takt.arrival;

import android.content.*;

public class RestoreReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent intent) {
        PendingResult pending = goAsync();
        try {
            ArrivalEngine.reconcile(c.getApplicationContext(), true)
                .addOnCompleteListener(t -> pending.finish());
        } catch (Exception e) {
            ArrivalEngine.prefs(c).edit().putString("error", e.toString()).apply();
            pending.finish();
        }
    }
}
