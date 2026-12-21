"""
Smoke test for packaged (PyInstaller) builds of AU2, run by the release workflow via `au2 --self-test`.

Frozen builds can silently lose things that work fine from source: modules that are only imported
dynamically (plugins), data files (HTML templates) and lazily-imported optional dependencies
(the kill graph silently skips itself if pyvis is missing). This checks all of those.
"""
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
    blessed.Terminal()
    print("Interactive UI imports OK")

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
