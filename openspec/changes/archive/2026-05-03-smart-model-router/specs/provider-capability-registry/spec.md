## ADDED Requirements

### Requirement: Provider 能力宣告
每個 VoiceProvider 實作 SHALL 透過 class-level `capabilities` 屬性宣告自身支援的能力集合，型別為 `frozenset[str]`。未宣告時預設為空集合（不具備任何選用能力）。

#### Scenario: Provider 宣告支援 tool call
- **WHEN** 一個 VoiceProvider subclass 設定 `capabilities = frozenset({"tool_call"})`
- **THEN** registry 查詢時該 provider 被視為支援 tool call

#### Scenario: Provider 未宣告能力
- **WHEN** 一個 VoiceProvider subclass 未 override `capabilities`
- **THEN** 該 provider 被視為不支援任何選用能力，等同 `frozenset()`

### Requirement: Capability 常數定義
系統 SHALL 在集中位置定義 capability 字串常數，避免散落的魔術字串。

#### Scenario: 使用常數引用能力
- **WHEN** router 或 provider 需要引用 tool call 能力
- **THEN** 應使用定義好的常數（如 `Capability.TOOL_CALL`），不直接使用裸字串

### Requirement: Capability Filter 查詢
系統 SHALL 提供查詢介面，給定一組所需能力，回傳 provider registry 中所有滿足條件的 provider id 清單。

#### Scenario: 查詢支援 tool call 的 provider
- **WHEN** 傳入所需能力 `{"tool_call"}`
- **THEN** 回傳所有 `capabilities` 包含 `"tool_call"` 的 provider id 清單

#### Scenario: 所需能力為空集合
- **WHEN** 傳入空的所需能力集合
- **THEN** 回傳所有已註冊的 provider id（無能力限制）

#### Scenario: 無 provider 滿足所需能力
- **WHEN** 傳入的所需能力沒有任何 provider 支援
- **THEN** 回傳空清單
