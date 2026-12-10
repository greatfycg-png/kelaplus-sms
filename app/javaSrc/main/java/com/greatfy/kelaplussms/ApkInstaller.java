package com.greatfy.kelaplussms;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.util.Log;

import java.io.File;

/**
 * Kelaplus SMS : installe la mise à jour téléchargée DANS l'application (cache/maj/KelaplusSMS.apk). Android demande toujours une confirmation
 * (« Mettre à jour ») : une application ne peut pas s'installer en silence.
 */
public class ApkInstaller {
    private static final String TAG = "KelaplusSmsMaj";

    /** Android 8 et plus : l'utilisateur doit avoir autorisé CETTE application à installer des applications ; avant, la fenêtre d'Android s'en charge. */
    public static boolean peutInstaller(Context contexte) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return true;
        }
        return contexte.getPackageManager().canRequestPackageInstalls();
    }

    /** Ouvre le réglage « Installer des applications inconnues » de Kelaplus SMS. */
    public static boolean ouvrirAutorisation(Context contexte) {
        try {
            Intent intention;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                intention = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + contexte.getPackageName()));
            } else {
                intention = new Intent(Settings.ACTION_SECURITY_SETTINGS);
            }
            intention.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            contexte.startActivity(intention);
            return true;
        } catch (Throwable e) {
            Log.e(TAG, "Réglage inaccessible : " + e);
            return false;
        }
    }

    /** Ouvre l'installateur d'Android sur le fichier téléchargé. */
    public static boolean installer(Context contexte, String nomFichier) {
        try {
            File f = new File(new File(contexte.getCacheDir(), ApkProvider.DOSSIER), nomFichier);
            if (!f.isFile()) {
                return false;
            }
            Uri uri = Uri.parse("content://" + ApkProvider.AUTORITE + "/" + ApkProvider.DOSSIER + "/" + nomFichier);
            Intent intention = new Intent(Intent.ACTION_VIEW);
            intention.setDataAndType(uri, "application/vnd.android.package-archive");
            intention.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            contexte.startActivity(intention);
            return true;
        } catch (Throwable e) {
            Log.e(TAG, "Installation impossible : " + e);
            return false;
        }
    }
}
