# CSV Lens

**See exactly what made it into your CSV totals.**

CSV Lens is a lightweight, dependency-free Python command-line application for routine CSV quality checks, data cleaning and local reporting. It uses an explicit allowlist, typed values, duplicate checks and exact decimal arithmetic. No account, service, API or upload is required.

[View the synthetic report source](examples/synthetic-report.html) · download the HTML file and open it locally in your browser. The example is fictional and is not customer work.

## Example results
The included fixture contains 11 records: 6 accepted, 5 rejected, total 45.50 in the declared single unit/currency. One unapproved input column is omitted and one formula-like text value is escaped. The report includes category totals and validation reasons.

## Quick start

Requires Python 3.9+; tested on Linux with Python's standard library. No package installation.

    python3 -B csvlens.py inspect synthetic.csv
    python3 -B csvlens.py inspect synthetic.csv --show-headers
    python3 -B csvlens.py audit synthetic.csv --schema schema.json
    python3 -B csvlens.py audit synthetic.csv --schema schema.json --allow-group-labels --export demo-new

Open demo-new/report.html locally. The new directory includes cleaned.csv, issues.csv, summary.json, report.html and COMPLETE.json. No existing file or output directory is overwritten. Absence of COMPLETE.json means an incomplete export: do not share it. Its presence alone is not proof of success. Before delivery, require exit status 0, all five expected files, and a readable marker with status complete and accepted/rejected counts matching summary.json. Review the files for private data. Use a private output location and do not modify it concurrently. This marker does not guarantee atomic publication or crash durability. This five-file contract applies to the csvlens.py audit --export command; the legacy cleaner.py entry point writes four files and does not emit COMPLETE.json.

Inspect and audit are read-only without --export. By default inspect omits header names and audit omits category labels. Header names and categories can themselves be sensitive; explicitly opt in to disclose them locally.

## Define your own schema

Generate and review a typed allowlist instead of passing every column through:

    python3 -B csvlens.py schema --column category:text:required --column amount:decimal:required --group category --amount amount > my-schema.json

Use :optional for optional fields; date requires YYYY-MM-DD, decimal requires a decimal point, and --dedupe enables duplicate rejection using a required stable key. Use --delimiter semicolon or tab if appropriate. Schema field names begin with an ASCII letter and contain letters, digits and underscores, up to 40 characters.

## Quality and privacy

- UTF-8/BOM, up to 16 MiB, 100,000 records and 100 columns. Text and decimal precision are bounded.
- Invalid and duplicate records are excluded from totals. The issue log contains record/line numbers, approved column names and error codes, not rejected raw values.
- Text starting with spreadsheet formula markers gets an apostrophe prefix in CSV; import as text because subsequent conversion may remove the protection. Negative decimal numbers remain numeric. If escaping would collapse distinct accepted dedupe keys or group labels into the same exported text, read-only audit includes `export_identity_collision: true` and both export entry points fail before creating an output directory. Other text values may still lose distinguishability; CSV is not a reversible encoding for all spreadsheet imports. Review identity fields and use the original source for exact values.
- The HTML report escapes dynamic values, contains no remote assets and uses a restrictive content security policy. It includes accessible headings, tables, captions and acceptance indicators.
- Privacy depends on the user's allowlist and review; there is no automatic personal-data detection, currency conversion or financial advice. Keep input and reports in private storage. POSIX output permissions are restricted; Windows ACL support has not been verified.
- An exit status of 0 means validation completed, not that every row was valid. Status 2 means invalid input/schema/output or a failure to write the stdout summary. If writing the summary raises a handled error after the files were completed, CSV Lens reports that fact and retains the files; verify them before any delivery. A buffered stdout flush failure at interpreter shutdown may have a different exit status. Do not assume an exit 2 means there are no output files. Status 3 is --fail-on-rejected with rejected rows, without an export.

## Tests

    python3 -B -m unittest -v

The tests use synthetic fixtures and cover schema validation, malformed inputs, duplicate rows, exact decimal totals, format handling, formula injection safeguards, escaped HTML, read-only defaults and no overwrite.

## License and provenance

MIT. Original application, validation engine, example and tests created for this personal open-source project. No customer data, third-party runtime dependencies or external service credentials are included. The HTML is generated locally; browser screenshot rendering has not been independently tested. This repository does not claim a client engagement or guaranteed outcome.
