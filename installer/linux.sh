#!/usr/bin/env bash
# Linux uchun .deb va .tar.gz. Avval: python -m PyInstaller installer/zukkobek.spec --noconfirm
# Ishlatish: installer/linux.sh <yig'ilgan papka> <natija papkasi>
set -euo pipefail
app=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
here=$(dirname "$(realpath "$0")")
version=$(sed -n 's/^#define Version "\(.*\)"/\1/p' "$here/zukkobek.iss")
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

install -d "$root/opt" "$root/usr/bin" "$root/usr/share/applications" "$root/usr/share/icons/hicolor/256x256/apps" "$root/DEBIAN"
cp -r "$app" "$root/opt/zukkobek"
chmod -R u=rwX,go=rX "$root/opt/zukkobek"
ln -s /opt/zukkobek/Zukkobek "$root/usr/bin/zukkobek"
install -m 644 "$here/zukkobek.png" "$root/usr/share/icons/hicolor/256x256/apps/zukkobek.png"
cat > "$root/usr/share/applications/zukkobek.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Zukkobek
Comment=Shaxsiy AI yordamchi
Comment[ru]=Личный ИИ-помощник
Comment[en]=Personal AI assistant
Exec=/opt/zukkobek/Zukkobek
Icon=zukkobek
Categories=Utility;Education;
DESKTOP
cat > "$root/DEBIAN/control" <<CONTROL
Package: zukkobek
Version: $version
Architecture: $(dpkg --print-architecture)
Maintainer: Azizbek Abdiqodirov <azizbek-170@users.noreply.github.com>
Recommends: xdg-utils, playerctl, gnome-screenshot | scrot
Section: utils
Priority: optional
Description: Personal AI assistant in Uzbek, Russian and English
CONTROL
dpkg-deb --root-owner-group --build "$root" "$out/Zukkobek-Linux.deb"
tar -czf "$out/Zukkobek-Linux.tar.gz" -C "$root/opt" zukkobek
