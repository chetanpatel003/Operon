"""P2, inside files: read and search text (only when the user asks about a
file's contents), plain-text edits with a backup, image convert / resize /
rotate and PDF merge / split into new files (originals untouched), and
duplicates found by a hash computed on this computer."""

from ..command import CHANGE, READ
from ..pack import Pack, Verb, register

P = "P2"
CONTENT = "backend.companion.platform.content"
DOCS = "backend.companion.platform.docs"

PACK = register(Pack(P, "Inside files",
                     "Read and search inside files you ask about, edit plain text with a backup, convert pictures, "
                     "merge and split PDFs, find duplicates.",
                     default_on=True, verbs=(
    Verb("read", P, READ, f"{CONTENT}:read_text", {"": "Read {name}: its text went to Oculiz AI."}, contents=True,
         what="Read a file's text (only when you ask about it; the text goes to Oculiz AI)."),
    Verb("search_text", P, READ, f"{CONTENT}:search_text",
         {"": "Found “{needle}” in {things}.", "none": "No file in {where} mentions “{needle}”."}, contents=True,
         what="Find files that mention something."),
    Verb("text_replace", P, CHANGE, f"{CONTENT}:text_replace", {"": "Replaced “{old}” with “{new}” in {name} ({count})."},
         card="Replace “{old}” with “{new}” in {name}", undo="journal", what="Replace words in a plain-text file."),
    Verb("text_append", P, CHANGE, f"{CONTENT}:text_append", {"": "Added a line to {name}."},
         card="Add a line to {name}", undo="journal", what="Add a line to a plain-text file."),
    Verb("text_create", P, CHANGE, f"{CONTENT}:text_create", {"": "Made {name} in {where}."},
         card="Make {name} in {where}", undo="journal", what="Make a new plain-text file."),
    Verb("make", P, CHANGE, f"{DOCS}:make", {"": "Made {name} in {where}."},
         card="Make {name} in {where}", undo="journal",
         what="Make a finished document, PDF, spreadsheet, slide deck or page from what you write."),
    Verb("doc_create", P, CHANGE, f"{DOCS}:doc_create", {"": "Made {name} in {where}."},
         card="Make {name} in {where}", undo="journal", what="Make a new Word document."),
    Verb("doc_append", P, CHANGE, f"{DOCS}:doc_append",
         {"": "Added to {name}.{note}", "new": "Made {name} in {where}."},
         card="Add to {name}", undo="journal", what="Add paragraphs to a Word document."),
    Verb("sheet_chart", P, CHANGE, f"{DOCS}:sheet_chart",
         {"": "Added a {chart} chart of {y} against {x} to {name}, on {sheet}.{note}",
          "live": "Added a {chart} chart of {y} against {x} on {sheet} in {name}.{note}",
          "new": "Made {name} in {where}: your data on {sheet} with a {chart} chart of {y} against {x}. "
                 "The CSV is unchanged.",
          "sampled": "Made {name} in {where}: a {chart} chart of {y} against {x}. The CSV has {total} rows, too many "
                     "to plot, so it charts {points} spread evenly across them. The CSV is unchanged."},
         card="Chart {y} against {x} for {name}", undo="journal", what="Add a chart to a CSV or Excel spreadsheet."),
    Verb("sheet_edit", P, CHANGE, f"{DOCS}:sheet_edit", {"": "{did} on {sheet} in {name}.{note}"},
         card="Change {name}", undo="journal", what="Fill, format or sort cells in a spreadsheet, in Excel."),
    Verb("image_convert", P, CHANGE, f"{CONTENT}:image_convert",
         {"": "Made {things} as {fmt} in {where}; the originals are unchanged."},
         card="Make {fmt} copies of {things} in {where}", undo="journal", what="Convert pictures (new files)."),
    Verb("image_resize", P, CHANGE, f"{CONTENT}:image_resize",
         {"": "Made resized copies of {things} in {where}; the originals are unchanged."},
         card="Make resized copies of {things} in {where}", undo="journal", what="Resize pictures (new files)."),
    Verb("image_rotate", P, CHANGE, f"{CONTENT}:image_rotate",
         {"": "Made rotated copies of {things} in {where}; the originals are unchanged."},
         card="Make rotated copies of {things} in {where}", undo="journal", what="Rotate pictures (new files)."),
    Verb("pdf_merge", P, CHANGE, f"{CONTENT}:pdf_merge", {"": "Merged {count} PDFs into {name} in {where}."},
         card="Merge {things} into {name} in {where}", undo="journal", what="Merge PDFs into a new PDF."),
    Verb("pdf_split", P, CHANGE, f"{CONTENT}:pdf_split", {"": "Split {name} into {count} pages in {where}."},
         card="Split {name} into one PDF a page in {where}", undo="journal", what="Split a PDF into pages."),
    Verb("duplicates", P, READ, f"{CONTENT}:duplicates",
         {"": "Found {groups} of duplicates in {where}: {extra} using {size}.",
          "none": "No duplicates in {where}."},
         what="Find duplicate files (compared on this computer)."),
)))
