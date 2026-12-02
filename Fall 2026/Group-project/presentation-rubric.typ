// Group Project Presentation Evaluation Rubric (single US Letter page)
#set page(paper: "us-letter", margin: (x: 0.6in, y: 0.55in))
#set text(font: ("Libertinus Serif", "New Computer Modern"), size: 10.5pt)
#set par(leading: 0.5em)

#let blank(w) = box(width: w, stroke: (bottom: 0.5pt), height: 1em)

#align(center)[
  #text(size: 15pt, weight: "bold")[Group Project Presentation Evaluation]
  #v(-0.4em)
  #text(size: 10pt, style: "italic")[Elements of Data Science]
]

#v(0.3em)
#grid(
  columns: (auto, 1fr, auto, 1.6in),
  column-gutter: 6pt,
  row-gutter: 12pt,
  [*Group / topic:*], blank(100%), [*Date:*], blank(100%),
  [*Presenters:*], grid.cell(colspan: 3, blank(100%)),
  [], grid.cell(colspan: 3, blank(100%)),
  [*Evaluator:*], blank(100%), [], [],
)

#v(0.6em)

#let crit(title, items) = [
  #text(weight: "bold", size: 11pt)[#title]
  #v(-0.3em)
  #list(spacing: 0.45em, ..items)
]

#let hdr(body) = text(weight: "bold", fill: white)[#body]

#table(
  columns: (3.25in, 0.55in, 0.6in, 1fr),
  stroke: 0.6pt,
  inset: (x: 6pt, y: 7pt),
  align: (left + top, center + horizon, center + horizon, left + top),
  fill: (_, y) => if y == 0 { rgb("#3a4a5c") },
  hdr[Criterion], hdr[Points], hdr[Score], hdr[Comments],

  crit("1. Content", (
    [Clearly understands the dataset.],
    [Presents a strong understanding of the problem or research question.],
    [Analyzes the data effectively using appropriate techniques (descriptive statistics, visualizations, hypothesis testing, regression analysis, or k-means clustering).],
    [Presents clear and well-supported conclusions.],
    [Addresses potential limitations of the analysis.],
  )),
  [*5*], [], [],

  crit("2. Presentation", (
    [Delivers a clear, concise, and well-organized presentation within the time limit.],
    [Uses visuals effectively to support the content.],
    [Speaks confidently and professionally.],
    [Engages the audience.],
  )),
  [*3*], [], [],

  crit("3. Mechanics", (
    [Presentation is free of grammatical errors and typos.],
    [Slides are formatted well and easy to read.],
  )),
  [*1*], [], [],

  block(height: 0.9in, crit("4. Questions", (
    [Effectively answers questions from the audience in a clear and concise manner.],
  ))),
  [*1*], [], [],

  table.cell(fill: rgb("#e8ecf1"))[#align(right)[*Total*]],
  table.cell(fill: rgb("#e8ecf1"))[*10*],
  table.cell(fill: rgb("#e8ecf1"))[],
  table.cell(fill: rgb("#e8ecf1"))[],
)

#v(0.5em)
*Overall comments:*
#v(0.3em)
#block(width: 100%, height: 1fr, stroke: 0.6pt, radius: 2pt)
