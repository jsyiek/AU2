"""
Frontend-independent processing of component lists.

Every frontend (the terminal CLI, the GUI, ...) must apply the same transformations to the components returned by an
`Export`'s `ask` function before rendering them, and must validate user input in the same way. Keeping that logic here
ensures the frontends cannot drift apart.
"""
from typing import Dict, List

import html5lib

from AU2.html_components import HTMLComponent
from AU2.html_components.MetaComponents.ComponentOverride import ComponentOverride
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.plugins.util.game import soft_escape


def is_valid_html(to_validate: str, soft: bool = False) -> bool:
    """
    Returns whether `to_validate` is well-formed HTML.
    If `soft`, the text is first escaped as it would be when rendered without the HTML prefix.
    """
    if soft:
        to_validate = soft_escape(to_validate)
    parser = html5lib.HTMLParser(strict=True)
    try:
        parser.parse(f"<!DOCTYPE html>{to_validate}")
    except Exception:
        return False
    return True


def move_dependent_to_front(dependency: Dependency) -> None:
    # only the required element should have score False(=0) (and the rest True(=1))
    dependency.htmlComponents.sort(key=lambda h: h.identifier != dependency.dependentOn)
    assert (dependency.htmlComponents[0].identifier == dependency.dependentOn)


def merge_dependency(component_list: List[HTMLComponent]) -> List[HTMLComponent]:
    final = []
    deps: List[Dependency] = []
    for c in component_list:
        if isinstance(c, Dependency):
            deps.append(c)
        else:
            final.append(c)
    deps.sort(key=lambda d: d.dependentOn)
    if deps:
        d1 = deps[0]
        for d2 in deps[1:]:
            if d1.dependentOn == d2.dependentOn:
                d1.htmlComponents += d2.htmlComponents
            else:
                final.insert(0, d1)
                move_dependent_to_front(d1)
                d1 = d2
        final.insert(0, d1)
        # merge nested dependencies
        for c in final:
            if isinstance(c, Dependency):
                c.htmlComponents = merge_dependency(c.htmlComponents)
        move_dependent_to_front(d1)

    return final


def replace_overrides(component_list: List[HTMLComponent], existing_overrides=None) -> List[HTMLComponent]:
    override_map: Dict[str, ComponentOverride]
    if not existing_overrides:
        override_map = {o.overrides: o for o in component_list
                        if isinstance(o, ComponentOverride)}
    else:
        override_map = existing_overrides

    others: List[HTMLComponent] = [o for o in component_list if not isinstance(o, ComponentOverride)]
    final = []

    for component in others:
        if isinstance(component, Dependency):
            component.htmlComponents = replace_overrides(component.htmlComponents, override_map)
            final.append(component)
        elif component.identifier in override_map:
            override_map[component.identifier].replacement_effects(component,
                                                                   override_map[component.identifier].replace_with)
            final.append(override_map[component.identifier].replace_with)
        else:
            final.append(component)
    return final


def prepare_components(component_list: List[HTMLComponent]) -> List[HTMLComponent]:
    """Applies overrides and merges dependencies: what every frontend does to the output of `Export.ask`."""
    return merge_dependency(replace_overrides(component_list))
