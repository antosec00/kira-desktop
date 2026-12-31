import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: graph
    objectName: "teamMap"
    spacing: 10
    required property string draftText
    signal compose(string recipient)
    readonly property string teamId: teams.selectedId
    readonly property var members: teams.members
    readonly property var steps: teams.steps
    property string selected: ""
    readonly property var current: members.find(m => m.id === selected)
    readonly property var filteredSteps: !current ? steps : steps.filter(s => s.member_id === selected)
    readonly property var links: dependencies()
    readonly property int size: appearance.uiFont.pixelSize
    visible: members.length > 0
    onTeamIdChanged: selected = ""
    onMembersChanged: if (!members.some(m => m.id === selected)) selected = ""

    // Task IDs are local to a round. A partial snapshot must not invent a link.
    function dependencies() {
        const owners = new Map()
        const names = new Map()
        const linksByPair = new Map()
        for (const member of members)
            names.set(member.id, member.name || member.id)
        for (const step of steps)
            owners.set(step.round_index + "/" + step.id, step.member_id)
        for (const step of steps) {
            const to = step.member_id
            for (const dependency of step.depends_on || []) {
                const from = owners.get(step.round_index + "/" + dependency)
                if (from === to || !names.has(from) || !names.has(to))
                    continue
                const key = JSON.stringify([from, to])
                linksByPair.set(key, {from: from, to: to, label: names.get(from) + "  →  " + names.get(to)})
            }
        }
        return Array.from(linksByPair.values())
    }

    RowLayout {
        Layout.fillWidth: true
        Text {
            text: qsTr("Collaborazioni")
            color: appearance.colors.text
            textFormat: Text.PlainText
            font.family: appearance.uiFont.family
            font.pixelSize: graph.size + 2
            font.weight: Font.DemiBold
            Layout.fillWidth: true
            elide: Text.ElideRight
        }
        KButton {
            objectName: "teamShowAll"
            text: qsTr("Tutti gli agenti")
            subtle: true
            enabled: !!graph.current
            onClicked: graph.selected = ""
        }
    }
    GridLayout {
        id: nodes
        Layout.fillWidth: true
        columnSpacing: 10
        rowSpacing: 8
        // Balance the rows without squeezing the labels at larger font sizes.
        readonly property int capacity: Math.max(1, Math.min(5,
            Math.floor((graph.width + columnSpacing) / (graph.size * 15 + columnSpacing))))
        columns: Math.max(1, Math.ceil(graph.members.length /
            Math.max(1, Math.ceil(graph.members.length / capacity))))
        Repeater {
            model: teamMembersModel
            delegate: Button {
                id: node
                required property var record
                objectName: "teamNode_" + record.id
                readonly property string title: record.name || record.id
                readonly property string displayState: record.display_state || record.state || "waiting"
                readonly property string status: record.state_label || qsTr("In attesa")
                readonly property var tasks: graph.steps.filter(step => step.member_id === record.id)
                readonly property int done: tasks.filter(step => step.state === "completed").length
                readonly property string countText: tasks.length ? done + "/" + tasks.length : ""
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.minimumWidth: 0
                implicitHeight: Math.max(80, graph.size * 5 + 14)
                padding: 12
                checked: graph.selected === record.id
                onClicked: graph.selected = checked ? "" : record.id
                hoverEnabled: true
                HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                Accessible.name: title + " · " + status + " " + countText
                KToolTip { visible: node.hovered; text: node.title + " · " + node.record.id }
                background: Rectangle {
                    radius: 13
                    color: node.checked ? appearance.colors.accentSoft : node.hovered ? appearance.colors.hover : appearance.colors.surfaceAlt
                    border.color: node.checked || node.visualFocus ? appearance.colors.accent : appearance.colors.border
                    border.width: node.visualFocus ? 2 : 1
                }
                contentItem: ColumnLayout {
                    spacing: 6
                    RowLayout {
                        spacing: 7
                        StatusIndicator {
                            objectName: "teamStatus_" + node.record.id
                            state: ["failed", "blocked", "interrupted"].includes(node.displayState) ? "error"
                                : node.displayState === "planning" ? "running" : node.displayState
                            diameter: Math.max(14, graph.size)
                            animate: !teams.syncNotice
                            Accessible.name: node.status
                        }
                        Text {
                            Layout.fillWidth: true
                            text: node.title
                            textFormat: Text.PlainText
                            font.family: appearance.uiFont.family
                            font.pixelSize: graph.size
                            font.weight: Font.DemiBold
                            color: appearance.colors.text
                            elide: Text.ElideRight
                        }
                    }
                    RowLayout {
                        Text {
                            Layout.fillWidth: true
                            text: node.status
                            textFormat: Text.PlainText
                            font: appearance.uiFont
                            color: appearance.colors.muted
                            elide: Text.ElideRight
                        }
                        Text {
                            text: node.countText
                            textFormat: Text.PlainText
                            font: appearance.uiFont
                            color: appearance.colors.text
                        }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 4
                        radius: 2
                        color: appearance.colors.border
                        visible: node.tasks.length > 0
                        Rectangle {
                            height: parent.height
                            width: node.tasks.length ? parent.width * node.done / node.tasks.length : 0
                            radius: 2
                            color: appearance.colors.success
                        }
                    }
                }
            }
        }
    }
    Text {
        visible: graph.links.length > 0
        text: qsTr("Dipendenze tra agenti")
        textFormat: Text.PlainText
        color: appearance.colors.muted
        font: appearance.uiFont
    }
    Flow {
        id: edges
        visible: graph.links.length > 0
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredHeight: childrenRect.height
        spacing: 6
        Repeater {
            model: graph.links
            delegate: KButton {
                required property var modelData
                objectName: "teamLink_" + modelData.from + "_" + modelData.to
                width: Math.min(implicitWidth, edges.width)
                text: modelData.label
                toolTipText: text
                checked: graph.selected === modelData.from || graph.selected === modelData.to
                quietSelection: true
                onClicked: graph.selected = graph.selected === modelData.to ? modelData.from : modelData.to
            }
        }
    }
    Text {
        visible: !graph.current
        Layout.fillWidth: true
        text: qsTr("Seleziona un agente per filtrare gli incarichi.")
        textFormat: Text.PlainText
        color: appearance.colors.muted
        font: appearance.uiFont
        wrapMode: Text.Wrap
    }
    KButton {
        objectName: "teamComposeForAgent"
        visible: !!graph.current
        Layout.maximumWidth: graph.width
        text: qsTr("Scrivi a %1").arg(graph.current ? graph.current.name || graph.current.id : "")
        iconName: "feedback"
        enabled: !teams.messagePending && (!graph.draftText || teams.recipientDraft === graph.selected)
        onClicked: graph.compose(graph.selected)
    }
}
