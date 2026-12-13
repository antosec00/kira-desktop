import QtQuick
import QtQuick.Controls

ComboBox {
    font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
    id: control
    // A chip is a compact pill for the composer; the popup keeps the full width.
    property bool chip: false
    // Optional: a function giving one line of muted detail for a row (shown at its right).
    property var detailFor: null
    // Optional: a function giving how many of four dots to draw before a row's detail
    // (Kira Cloud's quota: how much a model uses); 0 draws none.
    property var dotsFor: null
    // Optional: a function telling which rows show their detail in the success colour (Kira Eco).
    property var accentFor: null
    // Optional: a function giving the name of a small icon drawn before a row (for example "wave").
    property var iconFor: null
    // Optional: a function giving a value for the end of a row, drawn by the `trailing` component
    // in a column of fixed width (`trailingWidth`) so that it lines up from row to row. The
    // component's parent offers `value`, `emphasized` and `highlightedInk`; a row without a
    // value leaves the column empty.
    property var trailingFor: null
    property Component trailing: null
    property real trailingWidth: 0
    // Optional: an item whose left edge and width the open list takes, to make room for long rows.
    property Item listSpan: null
    property real listSpanOffset: 0
    palette.dark: appearance.colors.muted
    hoverEnabled: true
    HoverHandler { cursorShape: appearance.pointerCursors && control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
    background: Rectangle {
        implicitWidth: control.chip ? 100 : 140
        implicitHeight: control.chip ? Math.max(30, appearance.uiFont.pixelSize + 17) : Math.max(40, appearance.uiFont.pixelSize + 27)
        radius: control.chip ? height / 2 : 8
        color: !control.enabled ? appearance.colors.disabled : control.down ? appearance.colors.pressed : control.chip ? (control.hovered ? appearance.colors.hover : "transparent") : appearance.colors.surfaceAlt
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? appearance.colors.accent : control.hovered && !control.chip && control.enabled ? appearance.colors.accent : appearance.colors.border
    }
    // The list opens as a raised surface under the control. It is modal so a
    // wheel or click outside cannot scroll the host view away from the control
    // while the list stays open; the outside press only closes the list.
    popup: Popup {
        id: list
        objectName: "comboPopup"
        y: control.height + 4
        x: control.listSpan ? control.listSpanOffset : 0
        width: control.listSpan ? Math.max(control.listSpan.width, control.width) : Math.max(control.width, 120)
        onAboutToShow: control.listSpanOffset = control.listSpan ? control.listSpan.mapToItem(control, 0, 0).x : 0
        implicitHeight: Math.min(view.contentHeight + topPadding + bottomPadding, 360)
        padding: 6
        modal: true; dim: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        contentItem: ListView {
            id: view
            clip: true
            implicitHeight: contentHeight
            model: list.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            highlightMoveDuration: 0
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator { }
        }
        background: Rectangle {
            radius: 10
            color: appearance.colors.surfaceRaised
            border.color: appearance.colors.border
        }
    }
    // The built-in TextField display is literal; dropdown delegates also need
    // an explicit format for provider model, effort and session labels.
    delegate: ItemDelegate {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: entry
        required property var model
        required property int index
        readonly property bool emphasized: highlighted || down || visualFocus
        readonly property bool current: control.currentIndex === index
        width: ListView.view.width
        height: Math.max(34, appearance.uiFont.pixelSize + 20)
        readonly property string rowIcon: control.iconFor ? String(control.iconFor(entry.model) || "") : ""
        readonly property bool hasTrailing: control.trailing !== null && control.trailingWidth > 0
        readonly property real trailingSpace: hasTrailing ? control.trailingWidth + 14 : 0
        readonly property int rowDots: control.dotsFor ? Number(control.dotsFor(entry.model) || 0) : 0
        readonly property real dotsSpace: rowDots > 0 ? rowDotsItem.width + 7 : 0
        leftPadding: rowIcon.length > 0 ? 34 : 12; rightPadding: (rowDetail.visible ? rowDetail.width + 24 : 12) + trailingSpace + dotsSpace
        text: model[control.textRole]
        Accessible.name: rowTrailing.item && String(rowTrailing.item.Accessible.name || "").length > 0
            ? text + ", " + rowTrailing.item.Accessible.name : text
        palette.base: control.palette.base
        palette.text: control.palette.text
        palette.highlight: control.palette.highlight
        palette.highlightedText: control.palette.highlightedText
        font.weight: current ? Font.DemiBold : Font.Normal
        highlighted: control.highlightedIndex === index
        hoverEnabled: control.hoverEnabled
        HoverHandler { cursorShape: appearance.pointerCursors && entry.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
        KIcon {
            objectName: "comboRowIcon"
            visible: entry.rowIcon.length > 0
            name: entry.rowIcon
            ink: entry.emphasized ? entry.palette.highlightedText : appearance.colors.accent
            width: 16; height: 16
            anchors.left: parent.left; anchors.leftMargin: 11
            anchors.verticalCenter: parent.verticalCenter
        }
        Loader {
            id: rowTrailing
            objectName: "comboRowTrailing"
            readonly property var value: entry.hasTrailing && control.trailingFor ? control.trailingFor(entry.model) : null
            readonly property bool emphasized: entry.emphasized
            readonly property color highlightedInk: entry.palette.highlightedText
            active: entry.hasTrailing && !!value
            sourceComponent: control.trailing
            width: control.trailingWidth
            anchors.right: parent.right; anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        UsageDots {
            id: rowDotsItem
            objectName: "comboRowDots"
            filled: entry.rowDots
            anchors.right: rowDetail.visible ? rowDetail.left : parent.right
            anchors.rightMargin: rowDetail.visible ? 7 : 12 + entry.trailingSpace
            anchors.verticalCenter: parent.verticalCenter
            // On a highlighted row the empty dots stay rings in the row's own ink.
            ink: entry.emphasized ? entry.palette.highlightedText : appearance.colors.text
            emptyInk: entry.emphasized ? entry.palette.highlightedText : appearance.colors.muted
        }
        Text {
            id: rowDetail
            objectName: "comboRowDetail"
            visible: text.length > 0
            anchors.right: parent.right; anchors.rightMargin: 12 + entry.trailingSpace
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, Math.max(0, (parent.width - entry.trailingSpace - entry.dotsSpace) * 0.6))
            text: control.detailFor ? String(control.detailFor(entry.model) || "") : ""
            textFormat: Text.PlainText
            elide: Text.ElideLeft
            horizontalAlignment: Text.AlignRight
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
            color: entry.emphasized ? entry.palette.highlightedText
                : control.accentFor && control.accentFor(entry.model) ? appearance.colors.success : appearance.colors.muted
        }
        contentItem: Text {
            text: entry.text
            textFormat: Text.PlainText
            font: entry.font
            color: entry.emphasized ? entry.palette.highlightedText : appearance.colors.text
            horizontalAlignment: entry.mirrored ? Text.AlignRight : Text.AlignLeft
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            implicitWidth: 100
            implicitHeight: 34
            radius: 7
            // Opaque rows: contrast is measured against the row itself, not the list behind it.
            color: entry.down ? Qt.darker(entry.palette.highlight, 1.08)
                              : entry.emphasized ? entry.palette.highlight : appearance.colors.surfaceRaised
            border.width: entry.visualFocus ? 2 : 0
            border.color: entry.palette.highlightedText
        }
    }
}
