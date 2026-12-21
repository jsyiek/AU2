"""
Smoke test for packaged (PyInstaller) builds of AU2, run by the release workflow via `au2 --self-test`.

Frozen builds can silently lose things that work fine from source: modules that are only imported
dynamically (plugins), data files (HTML templates) and lazily-imported optional dependencies
(the kill graph silently skips itself if pyvis is missing). This checks all of those.
"""
import os
import pkgutil
import ssl
import sys


def run_self_test() -> int:
    from AU2.__version__ import __version__
    print(f"AU2 {__version__}")

    from AU2.plugins.CorePlugin import AVAILABLE_PLUGINS
    print(f"Loaded {len(AVAILABLE_PLUGINS)} plugins:")
    for identifier in sorted(AVAILABLE_PLUGINS):
        print(f"  {identifier}")

    # the interactive UI and its terminal library (blessed loads platform-specific modules dynamically);
    # works without a real terminal, e.g. on a CI runner
    import AU2.frontends.inquirer_cli  # noqa: F401
    import blessed
    import jinxed.terminfo
    blessed.Terminal()
    print("Interactive UI imports OK")
    print(f"Terminal definitions: {len(list(pkgutil.iter_modules(jinxed.terminfo.__path__)))}")

    # HTTPS needs CA certificates (frozen builds bring their own via certifi, see au2_launcher.py);
    # only enforced when frozen, since some source Python installs legitimately have none configured
    if getattr(sys, "frozen", False) and (
        not os.path.isfile(os.environ.get("SSL_CERT_FILE", ""))
        or ssl.create_default_context().cert_store_stats()["x509_ca"] == 0
    ):
        print("TLS certificates MISSING")
        return 1
    print("TLS certificates OK")

    # optional dependencies used by the kill graph visualiser (ScoringPlugin)
    from pyvis.network import Network
    import lxml.html

    net = Network(directed=True, cdn_resources="in_line", select_menu=True)
    net.add_node(1, label="self-test-node-a")
    net.add_node(2, label="self-test-node-b")
    net.add_edge(1, 2)
    html = net.generate_html()
    if "self-test-node-a" not in html:
        print("Kill graph rendering FAILED")
        return 1
    lxml.html.fromstring("<html>ok</html>").text_content()
    print("Kill graph rendering OK")
    return 0


if __name__ == "__main__":
    sys.exit(run_self_test())
