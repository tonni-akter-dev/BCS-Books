"""ocr/ ফোল্ডারের সব .txt দেখে ocr/INDEX.md বানায়: কোন বই, কত পাতা, কোন পাতায় লেখা প্রায় নেই।"""
import pathlib, re
root = pathlib.Path("ocr")
rows, weak_all = [], []
for f in sorted(root.rglob("*.txt")):
    text = f.read_text(encoding="utf-8", errors="replace")
    parts = re.split(r"^===== পাতা (\d+) \(pdf \d+\) =====$", text, flags=re.M)
    pages = list(zip(parts[1::2], parts[2::2]))
    weak = [p for p, body in pages if len(body.strip()) < 80]
    rel = f.relative_to(root).as_posix()
    rows.append(f"| [{rel}]({rel}) | {len(pages)} | {len(text)//1000}k | {len(weak)} |")
    if weak:
        weak_all.append(f"- `{rel}`: {', '.join(weak[:40])}{' …' if len(weak) > 40 else ''}")
out = ["# OCR সূচি", "",
       "প্রতিটি বইয়ের OCR করা লেখা। ফাইল খুলে উপরের ডান দিকে **Copy raw file** আইকনে চাপলে পুরো লেখা কপি হবে।", "",
       "| ফাইল | পাতা | আকার (অক্ষর) | প্রায় ফাঁকা পাতা |", "|---|---|---|---|", *rows, "",
       "## প্রায় ফাঁকা পাতা (ছবি/মানচিত্র বা দুর্বল স্ক্যান; দরকার হলে ছবি দেখে পড়তে হবে)", "",
       *(weak_all or ["- নেই"])]
(root / "INDEX.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(rows))
