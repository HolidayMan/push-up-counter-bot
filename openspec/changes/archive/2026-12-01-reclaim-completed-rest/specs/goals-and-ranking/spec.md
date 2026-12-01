## ADDED Requirements

### Requirement: Release a fully earned rest day

An effective rest day SHALL become an ordinary completed goal day if the participant began the day without debt for any exercise, has at least one positive daily target, and credited repetitions meet each configured target separately. The date SHALL release its weekly rest slot, count toward the Daily streak and leave recurring weekdays intact.

#### Scenario: Complete both targets on recurring rest

- **WHEN** a debt-free member records 40 push-ups and 20 squats on a rest day with respective targets of 40 and 20
- **THEN** the date is a completed ordinary day, the weekly rest count decreases by one and the same weekday next week remains scheduled.

#### Scenario: Keep a day used to pay off debt

- **WHEN** a member begins a rest day owing repetitions and records enough repetitions to clear that debt
- **THEN** the date remains rest and the credited repetitions reduce the debt.
