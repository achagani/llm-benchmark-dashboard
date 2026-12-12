# Design decision

Direction: enterprise data-dense.

Rationale: the primary task is repeated model comparison across a high-cardinality metric set. A transposed table keeps every metric visible without a marketing hero or summary cards.

Density: compact. Numeric cells use tabular figures and a fixed table layout.

Type: the shared kit system sans stack. Model names wrap rather than truncate.

Colour: the shared light theme. Colour is reserved for the three-stop comparison scale. Arrow glyphs and accessible labels repeat best/worst meaning without colour.

Navigation: none. This is one work surface. Filters and priority controls stay directly above the table.

Interaction: native buttons, checkboxes, ranges, and a modal dialog. Every model edit is local and labelled. Destructive reset and delete actions require confirmation.

Responsiveness: six to eight columns share the available width at 1280 px. Below 640 px, the table gets its own labelled horizontal scroller so the page itself does not widen.

Deliberately not: dark mode, gradients, glass effects, decorative cards, a sidebar, or a chart that duplicates the table.
