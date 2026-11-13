package app

type Character struct {
	Name             string         `json:"name"`
	Identity         string         `json:"identity"`
	Abilities        map[string]int `json:"abilities"`
	ProficiencyBonus int            `json:"proficiency_bonus"`
	Skills           []string       `json:"skills"`
}

type State struct {
	ID                 string    `json:"id"`
	Version            int       `json:"version"`
	Location           string    `json:"location"`
	Character          Character `json:"character"`
	Inventory          []string  `json:"inventory"`
	KnownFacts         []string  `json:"known_facts"`
	EntrancePermission bool      `json:"entrance_permission"`
	DoorOpen           bool      `json:"door_open"`
	GuardAlert         bool      `json:"guard_alert"`
	AttemptedChecks    []string  `json:"attempted_checks"`
	QuestStatus        string    `json:"quest_status"`
	GameMinutes        int       `json:"game_minutes"`
	TurnCount          int       `json:"turn_count"`
	CheckCount         int       `json:"check_count"`
	ChecksSucceeded    int       `json:"checks_succeeded"`
}
