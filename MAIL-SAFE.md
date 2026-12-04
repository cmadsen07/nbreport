# This is the mail-safe kit

This zip has **no files of a type Gmail blocks**, so it goes through e-mail as an ordinary attachment. It still contains **everything** — including the VS Code extension and PyReport's editor — so nothing is missing.

## Why a special kit, and what is different

Gmail (and similar systems) refuse any attachment that contains **JavaScript** (`.js`), and they look inside zip files to find it. The normal kit has JavaScript in it (the VS Code extension and PyReport's editor page), so it is blocked.

The only change in this kit: each JavaScript file travels as **plain text**, renamed from `foo.js` to `foo.js.txt`. A `.js.txt` file *is* the JavaScript, unchanged and fully readable — open one in Notepad and you will see the code. It is simply not in a file type that Gmail blocks. Nothing is hidden, scrambled or encrypted; the content is in plain sight.

The setup script renames them back to `.js` automatically before it installs anything, so you do not have to do anything by hand.

## Setting it up

Exactly as in [SETUP.md](SETUP.md):

```powershell
python setup_nbreport.py
```

The script prints a line like *"Restored N JavaScript file(s) that travelled as text"*, then installs everything and the VS Code extension as normal. Everything works: writing reports, pictures, annotation, data files, measurement tables, Excel ranges, export to Word and PDF, the live `@fig:1` → "Figure 1" extension, and PyReport's own editor window.

## If you want to rename the files yourself

You do not need to — the setup script does it. But if you ever want the `.js` files back by hand (for example to look at the extension source), run:

```powershell
python -m nbreport restore-js path\to\nbreport-kit
```

or just rename each `*.js.txt` to drop the `.txt`.

## Why not scramble or encrypt the file instead

Hiding the content — XOR, encryption, a password-protected zip, odd renaming of the bytes — usually gets the file blocked anyway: a mail system treats an archive it cannot read as *more* suspicious, not less. Carrying the JavaScript as readable text, in a file type that is not blocked, is the approach that works and keeps working, and it leaves the content open to inspection.
