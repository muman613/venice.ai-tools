# Illustrated Story

Open a UTF-8 Markdown story, review its pages and save a PDF. The app runs
locally with WeasyPrint and Qt. It requires no account or Scribus installation.

## Open a story

Install the [suite](../README.md#installation) and run
`venice-ai-illustrated-story`. From a source checkout, activate the virtual
environment and run `python venice-ai-illustrated-story.py`. On Debian and
Ubuntu, install `libpango-1.0-0` and `libpangoft2-1.0-0` for text layout.

Save the [Harbor Light artwork](../images/manuals/harbor-light.png) beside
a file named `Harbor.md` and paste in this example.

```markdown
# Harbor Light

![The lighthouse](harbor-light.png){width="40%" align="right" wrap="true"}

The bell rang once, just as the sun slipped behind the island. I was trimming
the wick in the lantern room when a red boat drifted into the narrow channel below.

I knew that boat. My brother had painted it the summer we learned to row.
He had left a single stripe of bare wood along the rail, where our father
had carved our initials.

*Who had let it go?*

I took the stairs two at a time, pulling my coat on as I went. By the time I
reached the slip, the tide had carried the boat past the last piling. I caught
the painter with a boat hook and drew her in.

The second oar was missing. Under the seat, wrapped in a square of blue cloth,
lay a little brass key. It was still warm.

I looked up at the lighthouse. The lamp was burning. Someone had climbed the
stairs behind me.

---

## The letter

![Harbor](harbor-light.png){height="2in" align="left" wrap="true"}

**Then** I saw the paper.
```

Choose **Open Markdown…** and select `Harbor.md`. The preview shows the
illustration on the right and the story flowing down its left side.

![Harbor Light in Illustrated Story with text wrapping around the lighthouse.](../images/illustrated-story.png)

## Place illustrations

Use a local image path relative to the Markdown file. Place each image on its
own line with a blank line before the following paragraph. Add optional
attributes in braces immediately after the closing parenthesis.

| Markdown | Layout |
| --- | --- |
| `![Harbor](harbor-light.png)` | Center the image on its own line. Use its pixel size at 96 dpi and shrink it to fit the page if needed. |
| `![Harbor](harbor-light.png){height="2in" align="left" wrap="true"}` | Set the height and flow the following text along the right side. |
| `![Harbor](harbor-light.png){width="60%" height="8cm"}` | Fit the entire picture inside both limits and center it. |
| `![Harbor](harbor-light.png){width="250px" align="right"}` | Place the image on the right with the next paragraph below it. |

Width and height accept percentages of the printable area, inches (`in`),
centimeters (`cm`), millimeters (`mm`), points (`pt`) or pixels (`px`).
A number without a unit means pixels. The app preserves proportions and
fits the image within the page margins. A single dimension determines the
other. With both dimensions, the tighter limit controls the scale.

Use `align="left"` or `align="right"` with `wrap="true"`. Wrapping defaults
to `false`. When the image leaves less than 96 points for the text, the
next paragraph starts below it. For a new page, put `---` on a line by
itself with blank lines on both sides.

## Review and save

- Choose **Letter** or **A4** under **Page size**. Both use 48-point margins.
- Use **Previous**, **Next** or the **Page** field to move through the story.
  Choose **Fit page**, **Fit width**, **−** or **+** to adjust the preview.
- After editing the Markdown or replacing an image, select **Refresh Preview**
  to load the changes. If the preview fails, check the indicated image path
  or attribute and refresh again.
- Select **Export PDF…** and choose a destination. The app saves the exact
  PDF from the last successful preview. Keep the Markdown and images together
  for future edits.
