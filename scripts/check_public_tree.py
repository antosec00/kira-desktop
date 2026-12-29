#!/usr/bin/env python3
"""Check publishable Git content; heuristic review, not a guarantee of privacy.

Default: tracked and nonignored new working files. --ref REV checks that committed
tree instead. --history also checks reachable historical trees and commit emails
(all refs by default, or the selected revision's ancestry with --ref).
Only filenames/rule names are printed, never matching secret values.
"""

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEWED_BINARY = {
    "src/kira/ui/assets/kira-face.png":
        "a81fe86b6b3cec280a9f9a2390f6d480714cb643cb7d2180a581c139008fe2ba",
    "src/kira/ui/assets/aurora.webp":
        "3b0903f7911617613442663d5a58ecf229dc09ce00823c3abec5d47c1037410e",
    "src/kira/ui/assets/kira-mascot.png":
        "dea48d04e0e98f719ebaf425d90ebfc8a0373ba5f5d9a2d1d0b54bd099c8f134",
    # The application icon picture (512x512); every packaged size is rendered from it.
    "src/kira/ui/assets/kira-icon.png":
        "5bbb4090265388eb45cbc7f91061110efd7e42f76f55c80853ebf3d50ed63226",
    # Documentation and showcase media rendered by scripts/render_doc_screenshots.py
    # and scripts/render_showcase_media.py from synthetic fixture data.
    "docs/images/chat-dark.png":
        "8865d7692e08779b91fbd79431f91586587c13ac4c81b02421e82ab2fab2429a",
    "docs/images/chat-light.png":
        "b603865cbd85464c4a7bc5139754dbdd6a08c3af42c67d5c2ca5bd53008fc0e0",
    "docs/images/model-popover.png":
        "5bdc0db05b75ec9211b62e870a90d17fd5a35b62e0251cd0e6f5ac1f92063bf5",
    "docs/images/models.png":
        "4eb00fd521be40401355c99c3824cc9a3dd37234b5c808d4b0c17043df654f2a",
    "docs/images/settings.png":
        "a04ba0066c90e72f8fd3d0c84a062e4aa0504892a18d3a3752f0faa216ea4df2",
    "docs/images/model-filters.png":
        "54186b00ff4f8f93aceff8ddf7863ec417fc17738a4afbfea1665a9740153fbe",
    "docs/images/model-filters-en.png":
        "c348a499824eb4f2e8f3f6b0a9f2c44b09d2d3d9d7821251ae8f9ab8554528e3",
    "docs/images/settings-en.png":
        "5064865c55a427dcfcdf772d89711256dd9aad1e1853676afb35d4332bebfc2f",
    "docs/images/chat-dark-en.png":
        "dccf6573e3cc6b48b18a8c47c4cf999a07a13599970a9ddf51f158ac152608c3",
    "docs/images/chat-browser-en.png":
        "0137c05230703f4e209cd8d899519ff9c30cd044c54960104f82d9896256c78f",
    "docs/images/models-en.png":
        "77b62646969ec1b6f988aef01e73a5920a3e68ee30e99ec811e59224839d49eb",
    "docs/images/model-popover-en.png":
        "c5a6c97ea2f4e5b3a8a0ff2b360b4f8b3f11e010aaf02ff3f967bbeeca5ef21a",
    "docs/images/kira-showcase.gif":
        "62d355b62c1a022f4b17c8c1c944f570ca14052c23fc1a1448092b99102828f2",
    # Windows installer artwork rendered from the mascot, and the packaged icons
    # rendered from the icon picture, by scripts/render_installer_images.py.
    "packaging/windows/installer-welcome.bmp":
        "1d9cb10a24bb03fe24fad33fd09a5ebbbc9739aa0e2e14a753cb762d9479b058",
    "packaging/windows/installer-header.bmp":
        "68e16cbaf04e52207e9b23f221a415b3bf2f3dbdfc3da226d05db1efd5e73146",
    "packaging/windows/kira.ico":
        "46f26a06ac529b1a169a80d677f48a3322993743891e56618cda1e7b8a58363e",
    "packaging/icons/hicolor/16x16/apps/kira-desktop.png":
        "6c3ef88a98cd32c292711e453ef96016167a500cdeedafabbecfc4ad9e773556",
    "packaging/icons/hicolor/24x24/apps/kira-desktop.png":
        "ad0ff872e5dec783e1fd02c0ae932450deb31e8a64d04f01b088a6d9eb74df08",
    "packaging/icons/hicolor/32x32/apps/kira-desktop.png":
        "3da527691cfe27b6de2b19baca2995f9409bdb677a597aa6fb86cf6c0fd52ad1",
    "packaging/icons/hicolor/48x48/apps/kira-desktop.png":
        "6ac13436c57fc9c6a5bf9028f52318b1f362fb95ab94a82f4da11d56cb54ceed",
    "packaging/icons/hicolor/64x64/apps/kira-desktop.png":
        "892eeea9f8f0ee649f2aea189e64d784eee302532ea53fafb247579c2b58def8",
    "packaging/icons/hicolor/128x128/apps/kira-desktop.png":
        "fa15b9b221bdae5f08fa98ece25294e4d60b1bb1e59c2761195d3e12521b1eb9",
    "packaging/icons/hicolor/256x256/apps/kira-desktop.png":
        "2b3b3166f6fb8885275431918543ab8f27adb85e0cb607cce68eb7b7fc26883f",
    # Proof-of-work helper for the DeepSeek Web endpoint: the unmodified v1.0.0
    # release of AmanCode22/deepseek_pow_solver (MIT), a Rust-built module with no
    # imports (pure computation inside wasmtime). See docs/en/THIRD_PARTY_LICENSES.md.
    "src/kira/backends/deepseek_pow_solver.wasm":
        "fde55b7e43b00ce12ae8c08a272fc2e22a96c057e2f120fd7f4056506c10f144",
}
HISTORICAL_REVIEWED_BINARY = {
    "packaging/icons/hicolor/48x48/apps/kira-desktop.png": {
        "edceb503e135db62d6eb351ef688b01e12703329c2e3142b52165e1e8ddfd001",
    },
    "packaging/icons/hicolor/256x256/apps/kira-desktop.png": {
        "31e8bc78d7885b209567d9e7d08b0b2114f6aeaf010760e4049c3a8a3cc999e5",
    },
    "docs/images/chat-dark.png": {
        "9ece8dacaf69d4ed552adbd1ab06fdedda73175c21146a6edd7b5f1626fa2937",
        "04a33083480a04ac7df40d42c5d55a64f0ffc275d50a9500f28e5c6479247e23",
        "0d532259365ba6f5a4e94e2a2419548b31395b80017c4103bdc5dd4d58837c7e",
        "456accb29144ce12c4ca6bf46c468d0c6c0a7b89a5549b1ba804fa4e1ddeac32",
        "e250593fac75694d09957f6c1e1ad0e659b4f19943d7bff5084e9d747acd9c6e",
        "fc7cd61486277c2ac363ac7860bc178b4dbbd5e240bb80a2c99e9b9a3b64f30b",
    },
    "docs/images/chat-light.png": {
        "36b92d1eb3adc0a67a0d99cb134d18ab4c4172e91e1878956839faecfa603953",
        "240e2f371e600b55e0a39017a096a52d056aa16082cd248765400cd8401be40c",
        "2e7c51153914b10e35042ab6af12701ee1a85fd0d3405ae1e1bdac8a06fae987",
        "6cebf557c02e5c50150c9ff9759e572af2f8eb4e45f51ead1006ad293d0878c7",
        "bb094e3addbf7e306d945f54e294ba55a4bce111a5661e3ef28ebb19bac1a6b7",
        "ce291f4c961216a10724abc4428e8fd977bb719188e3e14da89257f23bf18e55",
    },
    "docs/images/model-popover.png": {
        "2bcc37328ff1881f1ae3d6218f82b1f0107fac4465b8577a3524506bd041b06c",
        "145a641e8ee47c57eaf3dcd876599419c0ea2bb538c4358e3faff726845d7852",
        "32d0b4c388298cafb24de25ad73f9f2992b5d3a55d2b5902b36577da6de7317c",
        "e6bf5b48f7be6f1dcd4e4b685613fc15f28081febc77021b1d9bf59e6379c79b",
        "f8d0e29924051e13e02e2d3ae753441a50c5636dcb7e33ce03b30e8819d4fd09",
    },
    "docs/images/models.png": {
        "ce437e18b56d3798540820bbfd09d5f56a07d70d2ee7d1406da2b6dbb653984a",
        "94fc57d7caeb0341a7fdfe858abe4bd35fa953f1e8803cb9f5351bc64987f243",
        "95460fada5d95a6d2a2b6e0c9651f3d6fae68b4520c363367320c618f83c175d",
        "97c53165d644643a967e84fdcc4a7672711de40dd48e2b080a0df26654e1578b",
        "da44e604f377745a6168223e3acadaac21908a8afe28d5d28be36333f2ff9e49",
        "fad14491b799abe415824a674166bbec04ba733837215e5d00daa5085b3acafd",
    },
    "docs/images/settings.png": {
        "f8fb69b353a8c5c85eb51657a34f34d2141f947bcdc4c4320b6b4eda351c647c",
        "746eb94edf506a091c32a163bfc488ceb4979fecb3039916c634516b0bcc0026",
        "81e33f26a43c0ecfb0306963a1ee7beb5202b3d8be01163009356cfbdf4a18e4",
        "b125f1aad891d9cd51404fb8e00caad585422bc61ceb78ee050cac3a36e3e3fe",
        "c953b4f7595c322fbc5ba4a0c6fd36fe7ced83f856e1cade92ec0cd698c32157",
        "d921946b0ac3fde61699a148411e2c09e763d30fb6ea6f83659dd8ad028effb1",
    },
    "docs/images/model-filters.png": {
        "09956fb9b76a92b93d91c02b983fe7c189717ebccfcb6596f08d8e672a5cb582",
        "9a9ccf144d1a846c84319f38c0e61e6089e071d7f1346926aa462c96956b6036",
        "bedd04286cbf5e07e04398128dc5eda16ad6315fcf17253fec3dd1a2b3f5379d",
    },
    "docs/images/chat-dark-en.png": {
        "aa16fbc41885930517eb05f3358783e4571071daad25d94168732dd78fcb4564",
        "0c70426300cc0eb0a813228110cdde19fdfb111909575fafd5eaa9d343516b4b",
        "0e52d967085c03715b860095e0dff5c4b711efe6a6460676b3c3224ea3dd5fee",
        "5aaa14d8513f9e677e1504505df6015fa8cd4fbaa402178a4f3776e7edad2a4b",
        "73ae8389bb5aa7554d564a81380eba84706db9668273b33d6fcd6b982035ac62",
    },
    "docs/images/chat-browser-en.png": {
        "57145b08bf60dacc56688e2157b8ef23ad8a88dbc4e54b4e85f6ff714927413b",
        "543125b22a8c17b6a2dd85d48e31b3009bc863a7470a327fdf41b408557e8b75",
        "f10d73711ba0e5aca2aa728d22e8888dc16debd4833ae6d2b22d54ad22af64df",
    },
    "docs/images/models-en.png": {
        "04c457fce80776edb4e012e4eb55166c99961b91c04edd336552325481c05d7f",
        "133652d7eff37fb304e6fc651acd1731e7dfafd87b2497f38b186a97f2cae754",
        "2adca707b2c6ba5df1333aa7c0540050b3a9acdefc728ed9cc71edee47d815aa",
        "9f40b5b7aedfc3da1e0221938a01ac615279fd181bf7e45d5f9cca15e4b08fb7",
        "e65140886a452a9765e5a084734c2b2b2e5076e8e68bafece010a77bec9b1c57",
    },
    "docs/images/model-popover-en.png": {
        "974a747f82e4a2e4f9ab1ef676e0beb15e8956c4e0808e4fa52461a623a33755",
        "03c9687caef873f39b0440b0ce879014527bf0e0d6a78efa2c5114604c9b0c03",
        "6700fa06fd33ec6bc62c7f782015637f6aa789fc0b520dccc3f40f04f573b1e6",
    },
    "docs/images/kira-showcase.gif": {
        "d98310938d8858a8a034a71587422ae4ecceace971fb61c080d1ae5d07633cf2",
        "1761dca7cf89e76ae5c40cd49ce019c05845c47dac1022cee96c07371907e70d",
        "66727c5d27bc6cc8873cd44e5bda976cb221d15d6e35baf7a43f1564d31c9d3c",
        "7cb23ae5845f51ab22cb2f70ccffc0428c5cd07fd5b2bec70262f70bd5f4f824",
        "d5989b31e67305584b72054345ee455f89706114b03036da31d92941112c6b3d",
    },
    "docs/images/model-filters-en.png": {
        "b624fac26e04ae00e50b44ad8803d7515fd7db3825bf1d59769fcd0a9536a6a5",
        "85f12e858a29f6c39814b5900286f0c43260f9418dcf8b77753c29ce8273c961",
    },
    "docs/images/settings-en.png": {
        "0bf77727e6ed5b4cdb8e00e90e18c93e1cd0e0fa2d5c4f481de066daab022a71",
        "8dedefab64bc181eee74e738b5d7094185ede04367c5597e4b2cbfc4ef10bbeb",
    },
    "packaging/windows/kira.ico": {
        "09e3172858d8dda93b560aec31f92cd54991798baf8f2dad7f09fbf108abe296",
        "356d7063b675911ffd79281764ad444c0c66a0e079d1b0357703fbf884b87ac5",
    },
}
HOME = re.compile(rb"/(?:home|Users)/[A-Za-z0-9_.-]+|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+")
FIXTURE_HOMES = {
    "tests/test_markdown.py": {b"/home/fixture"},
    "tests/test_ui_attachments_io.py": {
        b"/home/test", b"/home/file", b"/Users/Test", b"C:\\Users\\Test",
    },
    "docs/it/GUIDA_UTENTE.md": {b"/Users/...", b"C:\\Users\\..."},
    "docs/en/USER_GUIDE.md": {b"/Users/...", b"C:\\Users\\..."},
    # Invented user names: the report and feedback redaction rule must remove them.
    "tests/test_report_redaction.py": {
        b"/Users/Mario", b"/Users/anna", b"/Users/bob", b"/Users/mario", b"/home/a.b-c", b"/home/fixture",
        b"/home/zz", b"C:\\Users\\Jos", b"C:\\Users\\Mario", b"C:\\Users\\mario",
    },
    "tests/test_feedback.py": {
        b"/Users/Jos", b"/Users/giulia", b"/Users/mario", b"/home/a", b"/home/giulia", b"/home/mario",
        b"C:\\Users\\Giulia", b"C:\\Users\\Mario",
    },
}
# This file declares the reviewed synthetic examples above; other paths still fail.
FIXTURE_HOMES["scripts/check_public_tree.py"] = set().union(*FIXTURE_HOMES.values())
PATTERNS = {
    "assumed-personal-checkout": re.compile(rb"(?:~|\$HOME|\$\{HOME\})/projects/"),
    "private-key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "github-token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{60,})\b"),
    "provider-key": re.compile(rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}\b"),
    "aws-access-key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "slack-token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    "jwt": re.compile(rb"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\b"),
}


PUBLIC_KEY_PEM = re.compile(rb"-----BEGIN PUBLIC KEY-----\n[A-Za-z0-9+/=\n]+-----END PUBLIC KEY-----\n")


def public_key_file(path: Path, data: bytes) -> bool:
    """A published verification key: a .pub.pem holding one public key and nothing else."""
    return path.name.endswith(".pub.pem") and PUBLIC_KEY_PEM.fullmatch(data) is not None


def inspect_content(name: str, data: bytes, *, historical: bool = False) -> set[str]:
    problems = set()
    path = Path(name)
    if (name.startswith(("build/", "dist/", ".venv/"))
            or name.startswith("docs/evidence/")
            or (path.suffix in {".sqlite", ".sqlite3", ".db", ".pem", ".key", ".bundle"}
                and not public_key_file(path, data))
            or path.name in {"auth.json", "credentials.json", "id_rsa", "id_ed25519", ".env"}
            or (path.name.startswith(".env.") and path.name != ".env.example")):
        problems.add("private-file-or-raw-report")
    if data.startswith(b"SQLite format 3\x00"):
        problems.add("database")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        digest = hashlib.sha256(data).hexdigest()
        allowed = {REVIEWED_BINARY[name]} if name in REVIEWED_BINARY else set()
        if historical:
            allowed |= HISTORICAL_REVIEWED_BINARY.get(name, set())
        if digest not in allowed:
            problems.add("unreviewed-binary")
    normalized = data.replace(b"\\\\", b"\\")
    if set(HOME.findall(normalized)) - FIXTURE_HOMES.get(name, set()):
        problems.add("personal-home-path")
    for label, pattern in PATTERNS.items():
        if pattern.search(data):
            problems.add(label)
    return problems


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])


def inspect_repository(root: Path, ref: str | None = None, history: bool = False) -> set[str]:
    findings = set()
    seen = set()

    def inspect_tree(revision: str, *, historical: bool = False) -> None:
        for record in git(root, "ls-tree", "-rz", revision).split(b"\0"):
            if not record:
                continue
            metadata, raw_name = record.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            name = raw_name.decode()
            if (name, oid, historical) in seen:
                continue
            seen.add((name, oid, historical))
            if mode in {"120000", "160000"} or kind != "blob":
                findings.add(f"{name}: unreviewed-symlink-or-submodule")
                continue
            for rule in inspect_content(name, git(root, "cat-file", "blob", oid), historical=historical):
                findings.add(f"{name}: {rule}")

    if ref:
        inspect_tree(ref)
    else:
        names = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        for name in sorted(set(names.decode().split("\0")) - {""}):
            path = root / name
            if path.is_symlink():
                findings.add(f"{name}: unreviewed-symlink-or-submodule")
            elif path.is_file():
                for rule in inspect_content(name, path.read_bytes()):
                    findings.add(f"{name}: {rule}")
    if history:
        tip_oid = git(root, "rev-parse", ref).decode().strip() if ref else None
        for revision in git(root, "rev-list", ref or "--all").decode().splitlines():
            inspect_tree(revision, historical=(revision != tip_oid))
            metadata = git(root, "show", "-s", "--format=%ae%n%ce%n%B", revision)
            author, committer, message = metadata.split(b"\n", 2)
            for email in (author, committer):
                if not email.endswith((b"@example.invalid", b"@users.noreply.github.com")):
                    findings.add(f"commit {revision[:12]}: review-commit-email")
            for rule in inspect_content("commit-message", message):
                findings.add(f"commit {revision[:12]}: {rule}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--ref", help="Inspect a committed tree instead of working files")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    findings = sorted(inspect_repository(args.root, args.ref, args.history))
    for finding in findings[:40]:
        print(finding)
    if findings:
        print(f"FAIL: {len(findings)} publication-review findings (at most 40 shown)")
        return 1
    print("PASS: no publication-review findings in the selected scope")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
