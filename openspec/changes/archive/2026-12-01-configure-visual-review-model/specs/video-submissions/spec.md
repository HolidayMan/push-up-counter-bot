## ADDED Requirements

### Requirement: Configure the paid visual review model

The bot SHALL use `OPENAI_VISION_MODEL` to select the OpenAI model for paid visual review. An unset or blank value SHALL select the documented default. Local analysis SHALL run independently of this setting.

#### Scenario: An operator selects a model

- **WHEN** a submission requires paid visual review and the operator has set `OPENAI_VISION_MODEL`
- **THEN** the bot requests visual review with the configured model.

#### Scenario: An operator leaves the model blank

- **WHEN** a submission requires paid visual review and `OPENAI_VISION_MODEL` is unset or blank
- **THEN** the bot requests visual review with the documented default model.

#### Scenario: The backend is offline

- **WHEN** the bot processes a submission with the offline backend and `OPENAI_VISION_MODEL` is set
- **THEN** it uses only local analysis.
