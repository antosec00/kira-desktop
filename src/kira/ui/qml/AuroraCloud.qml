import QtQuick
import QtQuick.Layouts

// The account card directly below owns the exact balance. This companion
// compares percentages, keeping the server's two accounting modes distinct.
KButton {
    id: cloud
    objectName: "auroraCloud"
    implicitWidth: 216
    implicitHeight: meters.visible ? 76 : 58
    readonly property bool available: kiraCloudAccount.connected && !kiraCloudAccount.sessionExpired
        && !kiraCloudAccount.paymentRequired && kiraCloudAccount.serviceAvailable
    readonly property bool quota: available && kiraCloudAccount.quotaActive
    readonly property bool credit: available && !quota && kiraCloudAccount.totalAvailable > 0
    readonly property bool monthly: quota || (credit && kiraCloudAccount.monthlyLimit > 0)
    readonly property bool secondary: quota || (credit && kiraCloudAccount.hasExtraCredits)
    readonly property string notice: !kiraCloudAccount.connected || kiraCloudAccount.sessionExpired ? qsTr("Accedi a Kira")
        : kiraCloudAccount.paymentRequired ? kiraCloudAccount.planName
        : !available ? qsTr("Non disponibile")
        : quota ? (kiraCloudAccount.monthExhausted ? qsTr("Quota esaurita")
            : kiraCloudAccount.protectionTriggered ? qsTr("Limite giornaliero") : qsTr("Consumo"))
        : !credit ? qsTr("Credito esaurito")
        : monthly || secondary ? qsTr("Residuo") : qsTr("Credito disponibile")
    readonly property bool warning: !(quota || credit) || (quota &&
        (kiraCloudAccount.monthExhausted || kiraCloudAccount.protectionTriggered || kiraCloudAccount.monthWarn))
    readonly property int smallSize: Math.min(13, Math.max(10, appearance.uiFont.pixelSize - 2))
    readonly property string summary: [qsTr("Kira Cloud"), notice, month.summary, other.summary].filter(Boolean).join(" · ")
    Accessible.name: summary
    toolTipText: kiraCloudAccount.paymentRequired ? kiraCloudAccount.chatFooterText
        : credit ? summary + "\n" + kiraCloudAccount.chatFooterText : summary

    component Caption: Text {
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: appearance.colors.textSecondary
        font.family: appearance.uiFont.family
        font.pixelSize: cloud.smallSize
    }

    component Gauge: RowLayout {
        id: gauge
        required property string title
        required property real percent
        required property color ink
        readonly property string summary: visible ? title + " " + value.text : ""
        Layout.fillWidth: true
        spacing: 6
        Caption {
            Layout.preferredWidth: Math.round(cloud.smallSize * 5.2)
            text: gauge.title
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 5
            radius: 2.5
            color: appearance.colors.border
            Rectangle {
                height: parent.height
                width: parent.width * gauge.percent / 100
                radius: parent.radius
                color: gauge.ink
            }
        }
        Caption {
            id: value
            Layout.preferredWidth: Math.round(cloud.smallSize * 3.4)
            horizontalAlignment: Text.AlignRight
            text: gauge.visible ? Math.round(gauge.percent) + "%" : ""
            color: gauge.ink
            font.weight: Font.DemiBold
        }
    }

    contentItem: ColumnLayout {
        spacing: 2
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 11
            Layout.rightMargin: 9
            Layout.topMargin: 6
            spacing: 6
            Caption {
                Layout.fillWidth: true
                text: qsTr("Kira Cloud")
                color: appearance.colors.text
                font.pixelSize: Math.min(14, appearance.uiFont.pixelSize)
                font.weight: Font.DemiBold
            }
            Caption {
                visible: meters.visible
                Layout.maximumWidth: cloud.width * 0.44
                text: cloud.notice
                color: cloud.warning ? appearance.colors.warning : appearance.colors.textSecondary
            }
            KIcon {
                name: "chevron-right"
                implicitWidth: 13
                implicitHeight: 13
                ink: appearance.colors.muted
            }
        }
        ColumnLayout {
            id: meters
            visible: cloud.monthly || cloud.secondary
            Layout.leftMargin: 11
            Layout.rightMargin: 11
            Layout.bottomMargin: 7
            Layout.fillWidth: true
            spacing: 2
            Gauge {
                id: month
                objectName: "auroraCloudMonth"
                visible: cloud.monthly
                title: qsTr("Mese")
                percent: cloud.quota ? kiraCloudAccount.monthUsedPct
                    : cloud.monthly ? kiraCloudAccount.monthlyRemainingPct : 0
                ink: cloud.quota && kiraCloudAccount.monthExhausted ? appearance.colors.danger
                    : cloud.warning || (cloud.credit && percent <= 20) ? appearance.colors.warning : appearance.colors.accent
            }
            Gauge {
                id: other
                objectName: "auroraCloudOther"
                visible: cloud.secondary
                title: cloud.quota ? qsTr("Eco oggi") : qsTr("Extra")
                percent: cloud.quota ? kiraCloudAccount.ecoUsedPct
                    : cloud.secondary ? kiraCloudAccount.creditsRemainingPct : 0
                ink: (cloud.quota ? kiraCloudAccount.ecoExhausted : percent <= 20)
                    ? appearance.colors.warning : appearance.colors.success
            }
        }
        Caption {
            visible: !meters.visible
            Layout.fillWidth: true
            Layout.leftMargin: 11
            Layout.rightMargin: 11
            Layout.bottomMargin: 7
            text: cloud.notice
            color: cloud.warning ? appearance.colors.warning : appearance.colors.success
        }
    }
}
