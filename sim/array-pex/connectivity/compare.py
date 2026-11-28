# /// script
# requires-python = ">=3.10"
# dependencies = ["igraph==0.11.8"]
# ///
"""Compare flat fuse-aware KLT SPICE decks with their named ports and physical devices."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import argparse
import gzip
import hashlib
import json

import igraph


@dataclass
class Circuit:
    attributes: list
    edges: list
    interface: list
    cards: Counter
    nets: dict
    digest: str


def read_circuit(path):
    raw = (
        gzip.decompress(path.read_bytes())
        if path.suffix == ".gz"
        else path.read_bytes()
    )
    attributes, edges, nets = [], [], {}
    boundary, cards, placement = set(), Counter(), None
    interface = []
    active_subckt = None
    names = set()

    def vertex(tag):
        attributes.append(tag)
        return len(attributes) - 1

    def net(name):
        name = name.casefold()
        if name not in nets:
            nets[name] = vertex(
                ("named", name) if name in boundary or "__t" not in name else ("net",)
            )
        return nets[name]

    for line in raw.decode("ascii").replace("\n+", " ").splitlines():
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] == "*":
            if tokens[1:3] == ["device", "instance"]:
                placement = tuple(tokens[4:])
            continue
        if tokens[0].startswith("."):
            key = tokens[0].upper()
            if key not in {".SUBCKT", ".GLOBAL", ".ENDS"}:
                raise ValueError(f"Unsupported directive {tokens[0]}")
            tokens = [key, *(field.casefold() for field in tokens[1:])]
            if key == ".SUBCKT":
                if active_subckt is not None or len(tokens) < 3:
                    raise ValueError("Invalid or nested subcircuit declaration")
                active_subckt = tokens[1]
            elif key == ".ENDS":
                if len(tokens) != 2 or tokens[1] != active_subckt:
                    raise ValueError("Subcircuit closing directive does not match its declaration")
                active_subckt = None
            interface.append(tuple(tokens))
            if key in {".SUBCKT", ".GLOBAL"}:
                boundary.update(tokens[2:] if key == ".SUBCKT" else tokens[1:])
                boundary.add("0")
            continue
        tag, *fields = tokens
        if active_subckt is None:
            raise ValueError(f"Device {tag} outside the extracted subcircuit")
        kind = tag[0].upper()
        if tag.casefold() in names or placement is None:
            raise ValueError(f"Repeated or unplaced device {tag}")
        names.add(tag.casefold())
        if kind == "X":
            first_parameter = next(i for i, token in enumerate(fields) if "=" in token)
            terminals = fields[: first_parameter - 1]
            model = fields[first_parameter - 1]
            params = tuple(sorted(fields[first_parameter:]))
        elif kind in ("R", "C"):
            terminals = fields[:2]
            model, params = fields[2], tuple(fields[3:])
        else:
            raise ValueError(f"Unsupported device {tag}")
        cards[kind] += 1
        component = vertex(("device", kind, model, *params, *placement))
        placement = None
        for index, name in enumerate(terminals):
            # Keep even the order of resistor and capacitor terminals so no
            # unverified pin permutation is needed to establish equivalence.
            contact = vertex(("terminal", str(index)))
            edges.extend([(component, contact), (contact, net(name))])
    if [row[0].upper() for row in interface] != [".GLOBAL", ".SUBCKT", ".ENDS"]:
        raise ValueError(
            "Expected one flat extracted array subcircuit and global declaration"
        )
    if interface[1][1] != interface[2][1] or not names:
        raise ValueError("Missing or inconsistent array subcircuit")
    return Circuit(
        attributes, edges, interface, cards, nets, hashlib.sha256(raw).hexdigest()
    )


def compare(first, second):
    a, b = (read_circuit(p) for p in (first, second))
    if (
        a.interface != b.interface
        or a.cards != b.cards
        or Counter(a.attributes) != Counter(b.attributes)
    ):
        raise ValueError(
            "Interfaces, device parameters, physical sites or terminal populations differ"
        )
    classes = {tag: i for i, tag in enumerate(sorted(set(a.attributes)))}
    graphs = [
        igraph.Graph(n=len(t.attributes), edges=t.edges, directed=False) for t in (a, b)
    ]
    yes, mapping, _ = graphs[0].isomorphic_bliss(
        graphs[1],
        color1=[classes[t] for t in a.attributes],
        color2=[classes[t] for t in b.attributes],
        return_mapping_12=True,
    )
    if not yes:
        raise ValueError("The two physical circuit graphs differ")
    if sorted(mapping) != list(range(len(b.attributes))) or any(
        tag != b.attributes[mapping[i]] for i, tag in enumerate(a.attributes)
    ):
        raise ValueError("Non-bijective mapping or a mismatched vertex")
    if Counter(tuple(sorted((mapping[x], mapping[y]))) for x, y in a.edges) != Counter(
        tuple(sorted(e)) for e in b.edges
    ):
        raise ValueError("The proposed mapping does not preserve every connection")
    return {
        "input_sha256": [a.digest, b.digest],
        "devices": dict(a.cards),
        "nets": len(a.nets),
        "vertices": len(mapping),
        "edges": len(a.edges),
        "boundary_ports": len(a.interface[1][2:]),
        "all_parameters_and_connections_match": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.first, args.second), indent=2))
