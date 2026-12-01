## ADDED Requirements

### Requirement: Compare both exercises in the group ranking

The Mini App SHALL offer a combined group ranking with separate totals for push-ups and squats over the selected period. It SHALL include a participant eligible for either exercise and show zero for an exercise with no credited repetitions. Both exercise headings SHALL offer descending sort, breaking ties by the other exercise, name and user ID. Sorting SHALL occur before the ranking limit.

#### Scenario: Sort the combined week by squats

- **WHEN** a member selects the combined view for a week and taps the squat heading
- **THEN** the table shows both weekly totals and places the participant with more squats first.

#### Scenario: Include members who train one exercise

- **WHEN** one participant records push-ups and another has only an eligible squat goal in the selected period
- **THEN** both appear, with zero wherever there are no credited repetitions.
