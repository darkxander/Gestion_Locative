#!/bin/bash
# Crée « Gestion Locative.app » : double-clic pour lancer, Cmd-Q pour arrêter.
#
# Usage : scripts/creer_app_macos.sh [dossier_destination]
#   (par défaut ~/Applications). L'app exécute le code de ce dossier :
#   après un « git pull », elle utilise automatiquement la nouvelle version.
# Prérequis : uv (https://docs.astral.sh/uv/).
set -euo pipefail

PROJET="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-$HOME/Applications}"
APP="$DEST/Gestion Locative.app"
mkdir -p "$DEST"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/app.applescript" <<APPLESCRIPT
global pidServeur

on run
	set pidServeur to ""
	set urlFichier to POSIX path of (path to home folder) & "Library/Application Support/GestionLocative/serveur.url"
	try
		set pidServeur to do shell script "export PATH=\"\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:\$PATH\"; command -v uv >/dev/null || exit 3; rm -f " & quoted form of urlFichier & "; mkdir -p \"\$HOME/Library/Logs\"; cd " & quoted form of "$PROJET" & " || exit 4; nohup uv run --quiet gestion-locative < /dev/null > \"\$HOME/Library/Logs/GestionLocative.log\" 2>&1 & echo \$!"
	on error number n
		if n is 3 then
			display alert "uv n'est pas installé" message "Installez uv (https://docs.astral.sh/uv/) puis relancez Gestion Locative."
		else
			display alert "Impossible de lancer Gestion Locative" message "Consultez ~/Library/Logs/GestionLocative.log"
		end if
		quit
	end try
end run

on reopen
	try
		open location (do shell script "cat \"\$HOME/Library/Application Support/GestionLocative/serveur.url\"")
	end try
end reopen

on idle
	-- Si le serveur s'est arrêté (erreur), on ferme l'app
	if pidServeur is not "" then
		try
			do shell script "kill -0 " & pidServeur
		on error
			set pidServeur to ""
			display alert "Gestion Locative s'est arrêté" message "Consultez ~/Library/Logs/GestionLocative.log"
			quit
		end try
	end if
	return 5
end idle

on quit
	if pidServeur is not "" then
		do shell script "pkill -TERM -P " & pidServeur & " 2>/dev/null; kill -TERM " & pidServeur & " 2>/dev/null; true"
	end if
	continue quit
end quit
APPLESCRIPT

rm -rf "$APP"
osacompile -s -o "$APP" "$TMP/app.applescript"
# Identifiant propre à l'app
/usr/libexec/PlistBuddy -c "Set :CFBundleName 'Gestion Locative'" "$APP/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string fr.gestionlocative.app" "$APP/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier fr.gestionlocative.app" "$APP/Contents/Info.plist"

# Icône (générée par scripts/generer_icone.py)
if [ -f "$PROJET/scripts/GestionLocative.icns" ]; then
  cp "$PROJET/scripts/GestionLocative.icns" "$APP/Contents/Resources/applet.icns"
  rm -f "$APP/Contents/Resources/Assets.car"
  /usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$APP/Contents/Info.plist" 2>/dev/null || true
fi

# Re-signature locale (Info.plist modifié après compilation)
codesign --force --sign - "$APP" >/dev/null 2>&1 || true

echo "App créée : $APP"
echo "Code utilisé : $PROJET"
