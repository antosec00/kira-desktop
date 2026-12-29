import QtQuick

QtObject {
    required property bool connected
    required property bool recording
    required property bool needsDecision
    required property bool teamWorking
    required property string activity
    required property string statusText
    readonly property string phase: recording ? "voice" : !connected ? "offline"
        : needsDecision || activity === "waiting" ? "waiting"
        : teamWorking ? "team" : activity
    readonly property bool active: ["voice", "team", "thinking", "tools", "reply", "running", "queued"].indexOf(phase) !== -1
    readonly property string label: phase === "voice" ? qsTr("Dettatura in corso")
        : phase === "team" ? qsTr("Team al lavoro")
        : phase === "waiting" ? qsTr("In attesa") : statusText
    readonly property color ink: phase === "offline" ? appearance.colors.muted
        : phase === "error" || phase === "voice" ? appearance.colors.danger
        : phase === "waiting" || phase === "unconfirmed" ? appearance.colors.warning
        : phase === "team" ? (appearance.dark ? "#c5a1ff" : "#6e37af")
        : phase === "thinking" || phase === "queued" ? (appearance.dark ? "#87bcff" : "#21599c")
        : phase === "reply" || phase === "completed" ? (appearance.dark ? "#78e4cb" : "#006952")
        : appearance.colors.accent
    readonly property color light: active || phase === "waiting" || phase === "error" ? ink : "#8474eb"
}
