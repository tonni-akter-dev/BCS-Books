#!/usr/bin/env bash
# একটি পিডিএফের সব পাতা OCR করে ocr/<একই পথ>.txt বানায়।
# ব্যবহার: ocr_one.sh <pdf> <tessdata-dir> [প্রথম পাতা] [শেষ পাতা]
set -euo pipefail
PDF="$1"; TESSDATA="$2"
OUT="ocr/${PDF%.pdf}.txt"
WORK="$(mktemp -d)"
PAGES=$(pdfinfo "$PDF" | awk '/^Pages:/{print $2}')
FIRST="${3:-1}"; LAST="${4:-$PAGES}"
# ফাইলের নামে পাতার পরিসর থাকলে (যেমন -151-300.pdf) আসল বইয়ের পাতা নম্বর সেখান থেকে শুরু
OFFSET=1
if [[ "$(basename "$PDF")" =~ -([0-9]{3})-([0-9]{3})\.pdf$ ]]; then OFFSET=$((10#${BASH_REMATCH[1]})); fi
export PDF WORK TESSDATA OMP_THREAD_LIMIT=1
ocr_page() {
  n="$1"
  pdftoppm -f "$n" -l "$n" -r 300 -gray -png "$PDF" "$WORK/p$n"
  img=$(ls "$WORK"/p"$n"-*.png "$WORK"/p"$n".png 2>/dev/null | head -1)
  tesseract "$img" "$WORK/t$n" --tessdata-dir "$TESSDATA" -l ben+eng --psm 3 >/dev/null 2>&1 || : > "$WORK/t$n.txt"
  rm -f "$img"
}
export -f ocr_page
seq "$FIRST" "$LAST" | xargs -P "$(nproc)" -I{} bash -c 'ocr_page {}'
mkdir -p "$(dirname "$OUT")"
{
  echo "# উৎস: $PDF  |  PDF-এর পাতা: $PAGES  |  OCR: tesseract ben+eng (tessdata_best), 300 DPI"
  echo "# চিহ্ন: ===== পাতা <পুরো বইয়ের পিডিএফ-পাতা> (pdf <এই ফাইলের পাতা>) =====  (ছাপা পাতা নম্বর আলাদা হতে পারে)"
  for n in $(seq "$FIRST" "$LAST"); do
    echo; echo "===== পাতা $((OFFSET + n - 1)) (pdf $n) ====="
    cat "$WORK/t$n.txt" 2>/dev/null | sed -e 's/[[:space:]]*$//' | cat -s
  done
} > "$OUT"
rm -rf "$WORK"
echo "লেখা হলো: $OUT ($(wc -c < "$OUT") বাইট)"
