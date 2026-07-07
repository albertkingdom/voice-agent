## MODIFIED Requirements

### Requirement: 請求能力分類

The system SHALL determine the capabilities required for the current turn from the transcript text and return a `RequiredCapabilities` result for the router. The classification SHALL delegate to the `embedding-classifier` capability as the primary logic; the keyword rule set is retained only as the embedding classifier's internal low-confidence fallback. Threshold values and fallback details are specified in the `embedding-classifier` capability spec and SHALL NOT be duplicated here.

#### Scenario: Classification delegates to embedding classifier

- **WHEN** a transcript is passed to `classify()`
- **THEN** the result is produced by the `embedding-classifier` capability
- **AND** the return type remains `RequiredCapabilities`, so the router call site is unchanged

#### Scenario: 分類器發生例外

- **WHEN** the classifier raises any exception (model load failure, encode error, missing weights)
- **THEN** the system returns `RequiredCapabilities(tool_call=True)` as a safe fallback
