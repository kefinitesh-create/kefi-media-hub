/* Supabase connection. The publishable key is meant to be public. */
window.KEFI_CLOUD={
  url:'https://mwfzufuagsgitulynifa.supabase.co',
  key:'sb_publishable_ojHvdtIuJcAMcf6xQpYR3g_EdbfJusj',
  bucket:'kefi-hub'
};

/* SaveTube downloader server address (your hosted app.py). Leave empty to set it inside the app. */
window.KEFI_SAVETUBE_API='';

/* One-click Kefi Buddy download. Your GitHub repo as "owner/name" (e.g. 'kefimarketing/media-hub').
   Leave empty if the site is on github.io: it is worked out automatically. */
window.KEFI_REPO='kefinitesh-create/kefi-media-hub';

/* The app file the admin uploads by hand: GitHub repo -> Releases -> publish a release and attach this exact file name.
   Everyone then downloads it from the one download area at the bottom of the website. */
window.KEFI_APP_FILE='Kefi-Buddy-Windows.zip';
/* Mac files the admin attaches to the same Release (two Macs: Apple Silicon M1-M4, and older Intel) */
window.KEFI_APP_FILE_MAC_ARM='Kefi-Buddy-Mac-AppleSilicon.zip';
window.KEFI_APP_FILE_MAC_INTEL='Kefi-Buddy-Mac-Intel.zip';
