# requirements/

Place the **original assessment files** here. They are deliberately **not** in Git
(see `.gitignore`):

- `Poly_Packaging_Sample_Dataset.xlsx` - required: the importer reads it directly
  (`WORKBOOK_PATH` in `.env`).
- `Khalid_test.pdf` - the assessment brief (reference only; not needed to run the application).

Check they are present and unmodified:

```powershell
.\scripts\verify-source-files.ps1
```

The importer opens the workbook read-only and never modifies it.

These are confidential assessment materials: never commit or publish them. Without the workbook the application cannot be
initialised.
