"""Render the implemented Bayesian network as a standalone documentation SVG.

Run from the repository root with:
    uv run python scripts/generate_bayesian_diagram.py
"""

from pathlib import Path
from xml.etree import ElementTree as ET

from study_planner.inference.network import build_network

OUTPUT = Path(__file__).resolve().parents[1] / "docs/images/bayesian-network.svg"
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

# Positions express the documentation layout; edges and states come from the BN.
POSITIONS = {
    **{
        f"{kind}{index}": (48 + (index - 1) * 360 + offset, 196, 152, 80)
        for index in range(1, 4)
        for kind, offset in (("Difficulty", 0), ("Mastery", 168))
    },
    "Stress": (48, 390, 260, 88),
    "Readiness": (408, 390, 320, 88),
    "DaysToExam": (828, 390, 260, 88),
    "ExamSuccess": (408, 580, 320, 88),
}
COLORS = {
    "input": ("#f0f7ff", "#a7c6e9", "#245b91"),
    "latent": ("#f0edff", "#b8abeb", "#6044a0"),
    "outcome": ("#e8f7f2", "#81c7b2", "#176b55"),
}


def element(parent: ET.Element, tag: str, **attributes: object) -> ET.Element:
    """Append an SVG element, translating Python names to SVG attributes."""
    return ET.SubElement(
        parent,
        f"{{{SVG_NS}}}{tag}",
        {key.replace("_", "-"): str(value) for key, value in attributes.items()},
    )


def label(parent: ET.Element, x: float, y: float, text: str, **attrs: object) -> None:
    """Place a text label with shared, portable typography defaults."""
    element(parent, "text", x=x, y=y, fill="#172c43", **attrs).text = text


def generate_diagram() -> Path:
    """Build the model and render its actual edges and CPD state names.

    Fail if the model's variables change so a stale layout cannot silently omit
    new nodes. The fixed layout keeps the three concept pairs easy to compare.
    """
    network = build_network()
    if set(network.nodes()) != set(POSITIONS):
        raise ValueError("Network variables changed; update POSITIONS for the diagram.")

    svg = ET.Element(
        f"{{{SVG_NS}}}svg",
        {
            "viewBox": "0 0 1136 770",
            "width": "1136",
            "height": "770",
            "role": "img",
            "aria-labelledby": "title description",
            "font-family": "Inter, system-ui, -apple-system, Segoe UI, sans-serif",
        },
    )
    element(svg, "title", id="title").text = "Study planner Bayesian network"
    element(svg, "desc", id="description").text = (
        "Each of three concepts has a difficulty and mastery input pointing to "
        "Readiness. Readiness, Stress, and DaysToExam point to ExamSuccess. "
        "Colors distinguish observed inputs, latent readiness, and the outcome."
    )
    defs = element(svg, "defs")
    marker = element(
        defs,
        "marker",
        id="arrow",
        viewBox="0 0 10 10",
        refX=9,
        refY=5,
        markerWidth=7,
        markerHeight=7,
        orient="auto-start-reverse",
    )
    element(marker, "path", d="M 1 1 L 9 5 L 1 9 Z", fill="#7c8fa6")
    element(svg, "rect", width=1136, height=770, rx=20, fill="#ffffff")
    label(svg, 48, 53, "STUDY PLANNER / INFERENCE", font_size=12, letter_spacing=2)
    label(
        svg,
        48,
        94,
        "From concept evidence to exam success",
        font_size=30,
        font_weight=700,
    )
    label(
        svg,
        48,
        124,
        f"{len(network.nodes())} variables  ·  "
        f"{len(network.edges())} directed dependencies  ·  One exam, three concepts",
        font_size=15,
    )

    for index in range(1, 4):
        x = 32 + (index - 1) * 360
        element(
            svg,
            "rect",
            x=x,
            y=153,
            width=352,
            height=140,
            rx=16,
            fill="#f8fafc",
            stroke="#e2e8f0",
        )
        label(
            svg,
            x + 16,
            180,
            f"CONCEPT {index}",
            font_size=11,
            font_weight=700,
            letter_spacing=1.5,
        )

    # Draw connectors first so node cards sit cleanly above the arrow paths.
    edges = element(
        svg,
        "g",
        fill="none",
        stroke="#7c8fa6",
        stroke_width=2,
        marker_end="url(#arrow)",
    )
    concept_parents = sorted(
        network.predecessors("Readiness"), key=lambda name: POSITIONS[name][0]
    )
    for source, target in sorted(network.edges()):
        x, y, width, height = POSITIONS[source]
        if target == "Readiness":
            end_x = 448 + concept_parents.index(source) * 48
            path = (
                f"M {x + width / 2} {y + height} "
                f"C {x + width / 2} 334, {end_x} 334, {end_x} 386"
            )
        elif source == "Readiness":
            path = "M 568 478 L 568 576"
        elif source == "Stress":
            path = "M 178 478 C 178 536, 468 516, 468 576"
        elif source == "DaysToExam":
            path = "M 958 478 C 958 536, 668 516, 668 576"
        else:
            raise ValueError(f"No connector layout for {source} -> {target}")
        element(edges, "path", d=path)

    for name, (x, y, width, height) in POSITIONS.items():
        kind = (
            "latent"
            if name == "Readiness"
            else ("outcome" if name == "ExamSuccess" else "input")
        )
        fill, stroke, accent = COLORS[kind]
        card = element(svg, "g", id=name)
        element(
            card,
            "rect",
            x=x,
            y=y + 3,
            width=width,
            height=height,
            rx=12,
            fill="#172c43",
            opacity=0.05,
        )
        element(
            card,
            "rect",
            x=x,
            y=y,
            width=width,
            height=height,
            rx=12,
            fill=fill,
            stroke=stroke,
            stroke_width=1.5,
        )
        label(
            card,
            x + width / 2,
            y + 31,
            name,
            text_anchor="middle",
            font_size=16,
            font_weight=650,
        )
        cpd = network.get_cpds(name)
        states = " · ".join(cpd.state_names[name])  # type: ignore
        state_label = element(
            card,
            "text",
            x=x + width / 2,
            y=y + 56,
            text_anchor="middle",
            font_size=12,
            fill=accent,
        )
        state_label.text = states

    element(svg, "line", x1=48, y1=704, x2=1088, y2=704, stroke="#e2e8f0")
    for x, kind, text in (
        (48, "input", "Observed input"),
        (270, "latent", "Latent variable"),
        (486, "outcome", "Queried outcome"),
    ):
        fill, stroke, _ = COLORS[kind]
        element(
            svg, "rect", x=x, y=726, width=14, height=14, rx=4, fill=fill, stroke=stroke
        )
        label(svg, x + 24, 738, text, font_size=12)
    label(
        svg,
        1088,
        738,
        "Arrows indicate conditional dependencies",
        text_anchor="end",
        font_size=12,
    )

    ET.indent(svg, space="  ")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(ET.tostring(svg, encoding="unicode") + "\n", encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    print(generate_diagram())
