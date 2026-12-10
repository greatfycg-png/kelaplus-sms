package com.greatfy.kelaplussms;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;

/**
 * Kelaplus SMS : donne à l'installateur d'Android le droit de LIRE la mise à jour téléchargée par l'application (cache/maj/KelaplusSMS.apk), et rien d'autre.
 * Un fournisseur de contenu plutôt qu'un chemin de fichier : depuis Android 7, une application ne peut plus confier un « file:// » à une autre.
 * Seul le dossier cache/maj est servi ; tout chemin qui en sort est refusé.
 */
public class ApkProvider extends ContentProvider {
    public static final String AUTORITE = "com.greatfy.kelaplussms.apk";
    public static final String DOSSIER = "maj";

    private File fichierDe(Uri uri) throws FileNotFoundException {
        try {
            File racine = new File(getContext().getCacheDir(), DOSSIER).getCanonicalFile();
            String nom = uri.getLastPathSegment();
            if (nom == null || nom.isEmpty() || nom.contains("/") || nom.contains("..")) {
                throw new FileNotFoundException("Nom refusé");
            }
            File f = new File(racine, nom).getCanonicalFile();
            if (!f.getPath().startsWith(racine.getPath() + File.separator) || !f.isFile()) {
                throw new FileNotFoundException("Fichier introuvable");
            }
            return f;
        } catch (java.io.IOException e) {
            throw new FileNotFoundException(e.toString());
        }
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (mode != null && !mode.equals("r")) {
            throw new FileNotFoundException("Lecture seule");
        }
        return ParcelFileDescriptor.open(fichierDe(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        try {
            File f = fichierDe(uri);
            String[] colonnes = projection != null ? projection : new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
            MatrixCursor c = new MatrixCursor(colonnes);
            Object[] ligne = new Object[colonnes.length];
            for (int i = 0; i < colonnes.length; i++) {
                ligne[i] = OpenableColumns.SIZE.equals(colonnes[i]) ? (Object) Long.valueOf(f.length()) : (Object) f.getName();
            }
            c.addRow(ligne);
            return c;
        } catch (FileNotFoundException e) {
            return null;
        }
    }

    @Override
    public String getType(Uri uri) {
        return "application/vnd.android.package-archive";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        return 0;
    }
}
