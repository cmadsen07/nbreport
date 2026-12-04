"""Packaging and installing the VS Code extension (nbreport/vscode-extension) without Node tools.

A ``.vsix`` is a zip archive: ``extension/`` with the extension's files, an
``extension.vsixmanifest`` and ``[Content_Types].xml``.  VS Code installs it
with ``code --install-extension``; nothing goes to the Marketplace.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from typing import List, Optional
from xml.sax.saxutils import escape

EXT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vscode-extension")
FILES = ("package.json", "extension.js", "numbering.js", "renderer.js", "README.md")

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".md" ContentType="text/markdown"/>
<Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""


def manifest(pkg: dict) -> str:
    """The extension.vsixmanifest of the .vsix package, filled from package.json (name, version, publisher,
    description, VS Code engine).
    """
    return """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags></Tags>
    <Categories>Notebooks</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value=""/>
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
  </Assets>
</PackageManifest>
""".format(name=escape(pkg["name"]), version=escape(pkg["version"]), publisher=escape(pkg["publisher"]),
           display=escape(pkg.get("displayName", pkg["name"])), description=escape(pkg.get("description", "")),
           engine=escape(pkg["engines"]["vscode"]))


def build_vsix(target: Optional[str] = None, ext_dir: Optional[str] = None) -> str:
    """Package the extension from *ext_dir* (default: the one next to this install); returns the .vsix path."""
    ext_dir = ext_dir or EXT_DIR
    if not os.path.isfile(os.path.join(ext_dir, "package.json")):
        raise RuntimeError("no extension source in %s" % ext_dir)
    with open(os.path.join(ext_dir, "package.json"), encoding="utf-8") as fh:
        pkg = json.load(fh)
    target = target or os.path.join(tempfile.gettempdir(), "%s-%s.vsix" % (pkg["name"], pkg["version"]))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("extension.vsixmanifest", manifest(pkg))
        for name in FILES:
            zf.write(os.path.join(ext_dir, name), "extension/" + name)
    return target


def code_cli() -> Optional[str]:
    """VS Code's command-line tool (``code``)."""
    found = shutil.which("code")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        cand = os.path.join(base, "Microsoft VS Code", "bin", "code.cmd")
        if os.path.isfile(cand):
            return cand
    return None


def install(extensions_dir: Optional[str] = None, vsix: Optional[str] = None, ext_dir: Optional[str] = None) -> str:
    """Install the extension into VS Code; returns what VS Code printed.

    *vsix*: a ready ``.vsix`` to install.  *ext_dir*: build one from this
    extension-source folder (the kit's ``vscode-extension``).  Neither: build
    from the source next to this installation.
    """
    cli = code_cli()
    if cli is None:
        raise RuntimeError("VS Code's 'code' command was not found (VS Code ▸ Command Palette ▸ "
                           "'Shell Command: Install code command in PATH')")
    if vsix is None:
        source = ext_dir or EXT_DIR
        if not os.path.isfile(os.path.join(source, "package.json")):
            raise RuntimeError("the extension's source is not next to this installation; give the .vsix file "
                               "(python -m nbreport install-extension --vsix nbreport-references-0.4.0.vsix)")
        vsix = build_vsix(ext_dir=ext_dir)
    elif not os.path.isfile(vsix):
        raise RuntimeError("%s does not exist" % vsix)
    cmd: List[str] = [cli, "--install-extension", vsix, "--force"]
    if extensions_dir:
        cmd += ["--extensions-dir", extensions_dir]
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
    out = (res.stdout or "") + (res.stderr or "")
    if res.returncode != 0:
        raise RuntimeError("VS Code could not install the extension:\n" + out.strip())
    return out.strip()
