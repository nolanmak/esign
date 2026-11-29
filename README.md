# esign

Let your AI coding agent sign PDFs for you. `esign` is a small Claude Code / Codex skill (and a standalone CLI) that stamps **your own** signature image onto a PDF's signature line, fills the date, flattens the result so nothing can shift or be edited, and renders a preview so the agent can check its work.

It works on fillable forms (it finds signature and date fields for you) and on plain PDFs (give it a page and a box). Nothing is uploaded anywhere: it runs locally with `pypdf` and `reportlab`.

## Install

```bash
git clone https://github.com/nolanmak/esign.git
mkdir -p ~/.claude/skills && cp -R esign ~/.claude/skills/esign      # Claude Code
mkdir -p ~/.codex/skills  && cp -R esign ~/.codex/skills/esign       # Codex (optional)
python3 -m pip install --user pypdf reportlab
brew install poppler   # optional, for previews; macOS falls back to qlmanage
```

## Add your signature (once)

1. Make a PNG of your signature with a transparent or white background, cropped tight (about 1200x300 px):
   - **macOS Preview:** Markup › Sign › Create Signature (trackpad or camera), sign a blank PDF, then screenshot it.
   - **Paper:** sign in black ink, photograph it straight-on, crop it, and remove the background (Preview › Instant Alpha).
2. Register it:
   ```bash
   python3 ~/.claude/skills/esign/scripts/esign.py setup --image ~/Downloads/signature.png --name "Your Full Legal Name"
   python3 ~/.claude/skills/esign/scripts/esign.py whoami
   ```
   This copies the image and your name to `~/.config/esign/` (mode 600). The repo never stores a signature, and `.gitignore` blocks one from being committed.

## Use it

Ask your agent: *"Fill out this form and sign it"* or *"Sign page 3 of contract.pdf"*. The skill tells the agent how to find the line, sign only as you, flatten the result and check it visually.

Or by hand:

```bash
E=~/.claude/skills/esign/scripts/esign.py
python3 $E fields form.pdf                                                # list fields; flags [SIGNATURE?] / [DATE?]
python3 $E sign form.pdf --out form-signed.pdf --flatten                  # picks the one clear signature field
python3 $E sign form.pdf --out form-signed.pdf \
  --field "Signature of applicant" --date-field "Date" --flatten          # name the fields yourself
python3 $E sign form.pdf --out form-signed.pdf --page 3 --rect 72,140,320,158 --flatten   # plain PDF: box in PDF points, origin bottom-left
python3 $E preview form-signed.pdf --out-dir /tmp/esign-check             # PNGs to check placement
```

## Guardrails built into the skill

- It signs only as the configured person, never for a cofounder, client, witness or notary.
- It asks first when a document came from someone else, commits you to pay money or to a loan or guarantee, or is a contract you haven't seen.
- Signing is not submitting: it never emails, uploads or files anything on its own.
- Wet signatures, notarization, and platform-specific signing (DocuSign, IRS e-file PINs, bank portals) are flagged for you to do yourself.

## What this is not

A stamped signature image is a simple electronic signature. It's widely accepted for everyday business documents, but it is not a cryptographic digital signature, an identity-verified e-sign service, or a substitute for a wet signature where one is required (some government and tax filings). When in doubt, sign by hand.

## License

MIT
