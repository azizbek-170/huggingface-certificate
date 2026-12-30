#!/usr/bin/env bash
# Yig'ilgan dasturni bir marta ochib ko'radi: sahifa javob berishi va tillar bo'lishi kerak.
# Ishlatish: installer/check.sh <dastur fayli>
set -euo pipefail
home=$(mktemp -d)
# Vaqtinchalik uy papkasi: haqiqiy ma'lumotlarga tegmaydi
HOME=$home XDG_DATA_HOME=$home/data ZUKKOBEK_DETACHED=1 "$1" --no-browser --port 8077 &
pid=$!
trap 'kill $pid 2>/dev/null || true; wait $pid 2>/dev/null || true; rm -rf "$home"' EXIT
for _ in $(seq 60); do
  if curl -s -m 2 http://127.0.0.1:8077/ | grep -q 'data-lang="ru"'; then
    echo "Zukkobek ochildi"
    exit 0
  fi
  sleep 1
done
echo "Zukkobek javob bermadi"
find "$home" -name zukkobek.log -exec cat {} \;
exit 1
