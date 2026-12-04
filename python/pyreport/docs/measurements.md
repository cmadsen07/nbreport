# Data and measurement tables

## Data files

Measurement data can be stored inside the report and read by code.

- **Insert ▸ Data file…**, or drop the file on the page. Supported: CSV, TXT, TSV, DAT, LOG, Excel (`.xlsx`, `.xlsm`) and Touchstone (`.s1p` … `.s4p`), up to 200 MB.
- **CSV and text files** open the import wizard (the same as in PySheet): encoding, delimiter, decimal comma, thousands separator, header row, lines to skip, dates and column types, with a live preview of the first rows. *Import* stores the file with these settings.
- Then PyReport asks what to insert:
  - **Code that reads it**: a code block such as `sweep = data("sweep.csv")`, or for a Touchstone file a starter S-parameter plot
  - **A table of its values** (CSV/TXT): a normal table with the first 60 rows
  - **A sheet figure** (Excel): see [Sheet figures](sheets.md)
  - **Nothing**: the file is only stored, for code you write yourself
- The file itself is stored in the `.pyreport`. Code gets a private copy, so it cannot change the stored data.

Reading data in code: `data(name)`, `touchstone(name)`, `asset_path(name)`; see [Code and fields](code.md#functions-for-code-in-documents).

## Measurement tables

A measurement table records limits and measured values and computes PASS/FAIL.

### Creating one

**Insert ▸ Measurement table…** asks which columns you want and how many rows:

| Column | Holds |
|---|---|
| Parameter | What is measured |
| Unit | dB, V, mA, … |
| Min, Nominal, Max | The limits (either bound may be missing) |
| Measured | The measured value |
| Result | Computed: never typed |
| Note | Free text |

You can also turn any table output of code into one (see *From code* below).

### Filling it in

- Click a cell and type; **Tab** moves to the next cell. Add or remove rows and columns with **Format ▸ Table**.
- Values are kept exactly as typed. For the check, numbers are read from the text: units after the number (`19.6 dB`), decimal commas (`3,4`), thousands separators and exponents (`1.2e-3`) are fine.
- **Result** shows **PASS** (green) when Min ≤ Measured ≤ Max, **FAIL** (red) otherwise, and stays empty while nothing is measured. A failing measured value is tinted red.
- The table header shows a summary such as "3 of 4 pass, 1 fail" (and how many are not measured yet). Failing tables are listed in **Problems**.
- A measured cell can be a [field](code.md#fields), e.g. `{=gain.max():.2f}`, so the verdict follows your code's results.
- `{=verdict()}` anywhere in the text shows the document's overall result: PASS, FAIL or INCOMPLETE.

### Column roles, protocol mode and sign-off

Double-click the table's header line ("Measurement table · …") to open its settings:

- **What each column holds**: change a column's role, for example after adding a column.
- **Mode**:
  - *Record*: everything can be edited.
  - *Protocol*: the table becomes a fill-in form. Only the Measured and Note cells can be changed, rows and columns cannot be added or removed, and **Tab** jumps to the next empty measured cell. Use it for test protocols prepared in advance.
- **Sign-off**: tested by, date and equipment. They are shown under the table and exported with it.

### From code

- `display(df, style="measurement")` shows a DataFrame with PASS/FAIL, using its Min/Max/Measured columns (names like *min*, *lower*, *LSL*, *max*, *upper*, *USL*, *measured*, *value*, *actual* are recognised).
- Under every table output there is a **Make a measurement table** button: it freezes the values into a measurement table in the document.
- `table("tbl:meas")` reads a labelled measurement table back as a DataFrame, numbers converted.

### In Word

The table becomes a native Word table with the template's table style. The Result column is filled with PASS/FAIL on green or red, followed by the summary line and the sign-off.
