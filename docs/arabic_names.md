# Arabic names

In the Arabic interface every name a person reads is Arabic: payer, department, service, service category, rule titles,
reasons, advice, factors and error messages. Codes (service codes, request ids, reason codes such as MN-1-1) stay as they are.

How the names get their Arabic form (`rcm/localize`):

1. **Glossary** (`glossary.py`): hand-checked payers, service categories and departments. Add a line to extend it.
2. **Remembered translations** (`name_translations` table): every machine translation is stored once and reused by every batch.
3. **Machine translation** (`deep_translator`, Google): only names that are in neither of the first two, sent in groups of up to
   4000 characters, one name per line (a group whose answer has the wrong number of lines is split until it matches).
   A batch has a time budget (`RCM_TRANSLATE_BUDGET_SECONDS`, default 90 s); what is not done in time is finished by the next batch.
   If the network blocks it, the batch still finishes and those names show in English until a later batch translates them.

Only names of payers, departments, services and categories leave the server. No patient data is ever involved.

To correct a bad machine translation, insert a row with `origin = 'manual'` for the name's key (the upper-cased English name
with punctuation turned into single spaces); it wins over the machine's text for every later batch.

Switch off with `RCM_TRANSLATE_NAMES=false` (glossary and remembered names still work).

The Excel result of a batch uploaded from the Arabic interface also has Arabic sheet names, headers and words.
