import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Kira's operations in one turn, as a compact receipt: what it did in a line
// ("Ha letto 2 file · eseguito 1 comando"), its outcome, and the details on click.
KButton {
    id: group
    property int operationCount: 0
    property bool expanded: false
    property bool needsAttention: false
    property string outcome: "unknown"
    property bool motionEnabled: false
    // The owner's summary of the operations by kind; empty falls back to the count.
    property string summaryText: ""
    readonly property string outcomeLabel: outcome === "running" ? qsTr("in corso")
        : outcome === "waiting" ? qsTr("in attesa del browser")
        : outcome === "completed" ? qsTr("completato")
        : outcome === "error" ? qsTr("errore")
        : outcome === "unconfirmed" ? qsTr("esito non confermato")
        : outcome === "paused" ? qsTr("in pausa")
        : outcome === "queued" ? qsTr("in coda")
        : outcome === "cancelled" ? qsTr("annullato") : ""
    readonly property string summary: summaryText.length > 0 ? summaryText
        : operationCount === 1 ? qsTr("Attività di Kira · 1 operazione")
        : qsTr("Attività di Kira · %1 operazioni").arg(operationCount)
    // A completed receipt shows its tick; any other outcome is also written.
    readonly property bool outcomeWritten: outcomeLabel.length > 0 && outcome !== "completed"
    text: summary + (outcomeWritten ? " · " + outcomeLabel : "")
    leftAligned: true
    subtle: true
    destructive: needsAttention
    implicitWidth: 320
    implicitHeight: Math.max(34, groupContent.implicitHeight + 14)
    leftPadding: 10; rightPadding: 10; topPadding: 7; bottomPadding: 7
    toolTipText: expanded ? qsTr("Richiudi le operazioni; i risultati originali restano disponibili.")
        : qsTr("Apri le operazioni e consulta risultati, dati e comandi originali.")
    Accessible.name: summary + (outcomeLabel ? " · " + outcomeLabel : "")
    Accessible.description: toolTipText
    contentItem: RowLayout {
        id: groupContent
        spacing: 8
        StatusIndicator {
            id: groupStatus
            objectName: "toolGroupStatus"
            state: group.outcome
            animate: group.motionEnabled
            Layout.preferredWidth: 14; Layout.preferredHeight: 14; diameter: 14
            Accessible.ignored: true
        }
        Text {
            objectName: "toolGroupSummary"
            text: group.text; textFormat: Text.PlainText
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
            color: ["error", "unconfirmed", "waiting"].indexOf(group.outcome) >= 0 ? groupStatus.statusColor : appearance.colors.textSecondary
            Layout.fillWidth: true; Layout.minimumWidth: 0
            wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
        }
        Text {
            objectName: "toolGroupDetailsHint"
            text: group.expanded ? qsTr("Nascondi") : qsTr("Dettagli")
            textFormat: Text.PlainText
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
            color: appearance.colors.muted
            Layout.alignment: Qt.AlignVCenter
            Accessible.ignored: true
        }
        KIcon {
            name: group.expanded ? "chevron-down" : "chevron-right"
            ink: appearance.colors.muted
            Layout.preferredWidth: 12; Layout.preferredHeight: 12
            Layout.alignment: Qt.AlignVCenter
            Accessible.ignored: true
        }
    }
    background: Rectangle {
        radius: 9
        color: group.down ? appearance.colors.pressed : group.hovered ? appearance.colors.hover : appearance.colors.surface
        border.width: group.visualFocus ? 2 : 1
        border.color: group.visualFocus ? appearance.colors.accent
            : group.needsAttention ? groupStatus.statusColor : appearance.colors.border
    }
}
