# gui-interface — Spec Delta

## ADDED Requirements

### Requirement: The main window SHALL use the system window frame and a menu bar

The main window SHALL use the platform's native title bar, maximize and
resize, and SHALL provide File, View, Tools and Help menus with mnemonics and
standard accelerators that reach every action of the former status bar.

#### Scenario: Keyboard-only use

- **WHEN** a user presses Alt+V and chooses Text size, Appearance, Language or Show details
- **THEN** the change SHALL apply without using a pointer

#### Scenario: Update notice

- **WHEN** an update is ready or available
- **THEN** the status line SHALL show a focusable button or link for it

### Requirement: Preferences SHALL apply to every window and be persisted

Text size (100–200 %), font (sans-serif, serif, dyslexia-friendly),
appearance (system, light, dark), language and automatic update checks SHALL
be stored in the existing state file and SHALL apply to the main window,
panels built later and every custom dialog.

#### Scenario: Text size in a dialog

- **WHEN** the text size is 200 % and the About dialog opens
- **THEN** its text SHALL use the 200 % size and no row SHALL overlap another

#### Scenario: Private font unavailable

- **WHEN** the bundled OpenDyslexic font cannot be registered
- **THEN** the dyslexia-friendly option SHALL be disabled with an explanation

### Requirement: The workflow SHALL be three numbered steps

The window SHALL show Radio and firmware, Connect the radio and Flash as
stacked cards; the active step SHALL be expanded with an accent outline,
finished steps SHALL show a summary and a Change button, and the step column
SHALL scroll rather than clip at large text sizes.

#### Scenario: Ports are not probed before instructions are shown

- **WHEN** a radio and firmware file are chosen
- **THEN** step 2 SHALL open showing the bootloader instructions and stating the radio must be in bootloader mode before the ports are probed

#### Scenario: Batch flashing

- **WHEN** several ports are ticked and Flash is chosen
- **THEN** the firmware SHALL be flashed to each port in turn as before

### Requirement: Colours SHALL meet WCAG 2.2 AA

Theme colours SHALL be named tokens; text SHALL have at least 4.5:1
contrast and control and active outlines at least 3:1 against their
background in both themes; state SHALL be conveyed by text as well as colour.

#### Scenario: Contrast test

- **WHEN** the test suite runs
- **THEN** every listed token pair SHALL meet its minimum ratio

### Requirement: Card outlines SHALL be complete or absent

A card's outline SHALL be drawn on all four sides with the same width, or
not at all, and header or footer bands SHALL sit inside it.

#### Scenario: Active card

- **WHEN** a step is active
- **THEN** its 2 px accent outline SHALL be complete on all four sides
