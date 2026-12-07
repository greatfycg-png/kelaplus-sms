package com.greatfy.kelaplussms;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

import java.io.File;

/**
 * Kelaplus SMS : relance le service d'envoi quand le téléphone redémarre (ou que l'application vient d'être mise à jour), sans avoir à ouvrir l'application.
 *
 * Le service démarre sauf si l'utilisateur l'a désactivé (Réglages ▸ Fonctionner en arrière-plan) : Python écrit alors le drapeau « no_boot.flag » dans le
 * dossier de configuration (services/arriere_plan.py). Au moindre doute (dossier introuvable), le service démarre : mieux vaut un service de trop.
 *
 * Le service est lancé par réflexion (la classe ServiceOpensmssvc est générée à la compilation par python-for-android) : une erreur ne fait jamais planter
 * le récepteur.
 */
public class BootReceiver extends BroadcastReceiver {
    private static final String TAG = "KelaplusSmsBoot";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || intent.getAction() == null) {
            return;
        }
        String action = intent.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(action)
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)
                && !"android.intent.action.QUICKBOOT_POWERON".equals(action)
                && !"com.htc.intent.action.QUICKBOOT_POWERON".equals(action)) {
            return;
        }
        try {
            File drapeau = new File(new File(context.getFilesDir(), "config"), "no_boot.flag");
            if (drapeau.exists()) {
                Log.i(TAG, "Démarrage avec le téléphone désactivé par l'utilisateur.");
                return;
            }
            Class<?> service = Class.forName("com.greatfy.kelaplussms.ServiceOpensmssvc");
            service.getMethod("start", Context.class, String.class, String.class, String.class, String.class)
                    .invoke(null, context, "icon", "Kelaplus SMS", "Prêt à envoyer vos SMS", "");
            Log.i(TAG, "Service Kelaplus SMS relancé (" + action + ").");
        } catch (Throwable e) {
            Log.e(TAG, "Impossible de relancer le service : " + e);
        }
    }
}
