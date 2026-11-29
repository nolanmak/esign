#!/usr/bin/env python3
"""Stamp the user's saved e-signature onto a PDF.

Commands:
  whoami                                         show which signature image and signer name will be used
  setup --image PATH --name "Full Legal Name"   save a local override in ~/.config/esign/ (bundled copy is the default)
  fields PDF                                     list form fields (flags likely signature/date fields)
  sign PDF --out OUT [options]                   stamp the signature, optionally fill a date and flatten
  preview PDF [--out-dir DIR]                    render pages to PNG so you can check the result

Needs: pypdf, reportlab. preview needs pdftoppm (poppler) or falls back to macOS qlmanage.
"""
import argparse, datetime, io, json, os, re, shutil, subprocess, sys

CONFIG_DIR = os.path.expanduser("~/.config/esign")
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def _pick(fname):
    """Prefer a local override in ~/.config/esign, else the copy bundled with the skill."""
    local = os.path.join(CONFIG_DIR, fname)
    return local if os.path.exists(local) else os.path.normpath(os.path.join(BUNDLED, fname))


IMAGE = _pick("signature.png")
PROFILE = _pick("profile.json")
SIG_RE = re.compile(r"sign", re.I)
NOT_SIG_RE = re.compile(r"print|name|date|title", re.I)
DATE_RE = re.compile(r"date", re.I)


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def deps():
    try:
        import pypdf, reportlab  # noqa: F401
    except ImportError:
        die("missing deps: pip install pypdf reportlab")


def load_profile():
    if not os.path.exists(IMAGE):
        die(f"no signature found at {IMAGE}. Run: esign.py setup --image PATH --name 'Full Name'")
    prof = {}
    if os.path.exists(PROFILE):
        with open(PROFILE) as f:
            prof = json.load(f)
    return prof


def widgets(reader):
    """Yield (page_index, name, field_type, rect, value) for every form widget."""
    for pi, page in enumerate(reader.pages):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if a.get("/Subtype") != "/Widget":
                continue
            parent = a.get("/Parent")
            name = a.get("/T") or (parent.get_object().get("/T") if parent else None)
            ft = a.get("/FT") or (parent.get_object().get("/FT") if parent else None)
            val = a.get("/V") or (parent.get_object().get("/V") if parent else None)
            if name is None:
                continue
            yield pi, str(name), str(ft), [float(x) for x in a["/Rect"]], val


def is_sig(name, ft):
    return ft == "/Sig" or (SIG_RE.search(name) and not NOT_SIG_RE.search(name.replace("signature", "")))


def cmd_setup(a):
    if not os.path.exists(a.image):
        die(f"image not found: {a.image}")
    os.makedirs(CONFIG_DIR, exist_ok=True)
    img_dst = os.path.join(CONFIG_DIR, "signature.png")
    shutil.copyfile(a.image, img_dst)
    os.chmod(img_dst, 0o600)
    if a.name:
        prof_dst = os.path.join(CONFIG_DIR, "profile.json")
        with open(prof_dst, "w") as f:
            json.dump({"name": a.name}, f, indent=2)
        os.chmod(prof_dst, 0o600)
    print(f"saved local override signature -> {img_dst}" + (f"; signer name '{a.name}'" if a.name else ""))


def cmd_whoami(a):
    prof = load_profile()
    print(f"signature image: {IMAGE}")
    print(f"signer name: {prof.get('name', '(not set)')}")


def cmd_fields(a):
    deps()
    from pypdf import PdfReader
    r = PdfReader(a.pdf)
    found = False
    for pi, name, ft, rect, val in widgets(r):
        found = True
        tag = " [SIGNATURE?]" if is_sig(name, ft) else (" [DATE?]" if DATE_RE.search(name) else "")
        print(f"page {pi + 1} | {name!r} | {ft} | rect={[round(x, 1) for x in rect]} | value={val!r}{tag}")
    if not found:
        print("no form fields. Use: sign --page N --rect x0,y0,x1,y1 (PDF points, origin bottom-left). "
              "Run preview and look at the page to find the signature line.")


def cmd_sign(a):
    deps()
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    load_profile()
    r = PdfReader(a.pdf)
    all_w = list(widgets(r))

    targets = []  # (page_index, rect, field_name or None)
    if a.rect:
        if a.page is None:
            die("--rect needs --page")
        targets.append((a.page - 1, [float(x) for x in a.rect.split(",")], None))
    else:
        names = a.field or []
        if names:
            for n in names:
                hits = [w for w in all_w if w[1] == n]
                if not hits:
                    die(f"field {n!r} not found; run: esign.py fields {a.pdf}")
                targets += [(w[0], w[3], w[1]) for w in hits]
        else:
            hits = [w for w in all_w if is_sig(w[1], w[2])]
            if len(hits) != 1:
                listing = "\n  ".join(f"page {w[0] + 1}: {w[1]!r}" for w in hits) or "(none)"
                die(f"could not pick one signature field automatically. Candidates:\n  {listing}\n"
                    "Pass --field NAME (repeatable) or --page N --rect x0,y0,x1,y1")
            targets.append((hits[0][0], hits[0][3], hits[0][1]))

    img = ImageReader(IMAGE)
    iw, ih = img.getSize()
    w = PdfWriter()
    w.append(r)

    # Fill text values: clear signature text fields, set date if asked.
    values = {}
    for _, _, fname in targets:
        if fname:
            values[fname] = ""
    if a.date_field:
        values[a.date_field] = a.date or datetime.date.today().strftime("%m/%d/%Y")
    if values:
        for p in w.pages:
            w.update_page_form_field_values(p, values, auto_regenerate=False)
        w.set_need_appearances_writer(True)

    # Stamp the image into each target box, scaled to fit, left-aligned on the line.
    for pi, (x0, y0, x1, y1), _ in targets:
        page = w.pages[pi]
        pw, ph = float(page.mediabox.width), float(page.mediabox.height)
        box_w, box_h = x1 - x0, y1 - y0
        h = max(box_h + a.overhang, 14)
        wd = h * iw / ih
        if wd > box_w:
            wd = box_w
            h = wd * ih / iw
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(pw, ph))
        c.drawImage(img, x0 + 2, y0 + 1, wd, h, mask="auto")
        c.save()
        page.merge_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0])

    tmp = a.out + ".tmp.pdf"
    w.write(tmp)

    if a.flatten:
        r2 = PdfReader(tmp)
        vals = {}
        for _, name, _, _, val in widgets(r2):
            vals[name] = "" if val is None else str(val)
        w2 = PdfWriter()
        w2.append(r2)
        for p in w2.pages:
            if vals:
                w2.update_page_form_field_values(p, vals, auto_regenerate=True, flatten=True)
        w2.remove_annotations(subtypes="/Widget")
        if "/AcroForm" in w2._root_object:
            del w2._root_object["/AcroForm"]
        w2.write(a.out)
        os.remove(tmp)
    else:
        os.replace(tmp, a.out)

    where = ", ".join(f"page {pi + 1}" + (f" field {fn!r}" if fn else "") for pi, _, fn in targets)
    print(f"signed -> {a.out} ({where}){' [flattened]' if a.flatten else ''}")


def cmd_preview(a):
    out = a.out_dir or os.path.join(os.path.dirname(os.path.abspath(a.pdf)), "esign-preview")
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, os.path.splitext(os.path.basename(a.pdf))[0])
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm", "-r", "100", "-png", a.pdf, base], check=True)
    elif shutil.which("qlmanage"):
        subprocess.run(["qlmanage", "-t", "-s", "1100", "-o", out, a.pdf], check=True, capture_output=True)
    else:
        die("need pdftoppm (brew install poppler) or macOS qlmanage")
    for f in sorted(os.listdir(out)):
        if f.endswith(".png"):
            print(os.path.join(out, f))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    s = sub.add_parser("setup"); s.add_argument("--image", required=True); s.add_argument("--name")
    s = sub.add_parser("fields"); s.add_argument("pdf")
    s = sub.add_parser("sign"); s.add_argument("pdf"); s.add_argument("--out", required=True)
    s.add_argument("--field", action="append", help="signature field name (repeatable)")
    s.add_argument("--page", type=int, help="1-based page for --rect")
    s.add_argument("--rect", help="x0,y0,x1,y1 in PDF points (origin bottom-left)")
    s.add_argument("--date-field", help="text field to fill with the date")
    s.add_argument("--date", help="date text (default today, MM/DD/YYYY)")
    s.add_argument("--overhang", type=float, default=10, help="points the signature may rise above the box")
    s.add_argument("--flatten", action="store_true", help="bake all fields into the page (do this for filing)")
    s = sub.add_parser("preview"); s.add_argument("pdf"); s.add_argument("--out-dir")
    a = p.parse_args()
    {"whoami": cmd_whoami, "setup": cmd_setup, "fields": cmd_fields, "sign": cmd_sign, "preview": cmd_preview}[a.cmd](a)


if __name__ == "__main__":
    main()
