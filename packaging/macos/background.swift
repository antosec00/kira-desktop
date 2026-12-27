// Finder supplies the two live icons and their localized labels.
// Draw in points and store two resolutions for standard and Retina displays.
import AppKit

let canvas = NSSize(width: 660, height: 354)
let image = NSImage(size: canvas)
let green = NSColor(srgbRed: 0.075, green: 0.235, blue: 0.20, alpha: 1)
let gold = NSColor(srgbRed: 0.67, green: 0.29, blue: 0.105, alpha: 1)
let muted = NSColor(srgbRed: 0.30, green: 0.39, blue: 0.36, alpha: 1)

func centered(_ label: String, _ y: CGFloat, _ font: NSFont, _ color: NSColor) {
    let attributes: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color]
    let text = label as NSString
    let size = text.size(withAttributes: attributes)
    text.draw(at: NSPoint(x: (canvas.width - size.width) / 2, y: y), withAttributes: attributes)
}

for factor in [1, 2] {
    guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 660 * factor, pixelsHigh: 354 * factor,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
        bytesPerRow: 0, bitsPerPixel: 0), let ctx = NSGraphicsContext(bitmapImageRep: rep)
    else { fatalError("Cannot create the Finder background") }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = ctx
    ctx.cgContext.scaleBy(x: CGFloat(factor), y: CGFloat(factor))
    let start = NSColor(srgbRed: 1, green: 0.984, blue: 0.95, alpha: 1)
    let end = NSColor(srgbRed: 1, green: 0.936, blue: 0.82, alpha: 1)
    NSGradient(starting: start, ending: end)!.draw(in: NSRect(origin: .zero, size: canvas), angle: 90)
    centered("Kira Desktop", 285, NSFont(name: "Georgia-Bold", size: 33) ?? .boldSystemFont(ofSize: 33), green)
    centered("Trascina Kira nella cartella Applicazioni", 251, .systemFont(ofSize: 16, weight: .semibold), green)
    centered("Drag Kira to the Applications folder", 229, .systemFont(ofSize: 14), muted)
    let arrow = NSBezierPath()
    arrow.lineCapStyle = .round
    arrow.lineJoinStyle = .round
    arrow.lineWidth = 4
    arrow.move(to: NSPoint(x: 282, y: 145))
    arrow.line(to: NSPoint(x: 378, y: 145))
    arrow.move(to: NSPoint(x: 359, y: 164))
    arrow.line(to: NSPoint(x: 378, y: 145))
    arrow.line(to: NSPoint(x: 359, y: 126))
    gold.setStroke()
    arrow.stroke()
    centered("APPLE SILICON    ·    ANTEPRIMA  /  PREVIEW", 18,
             .systemFont(ofSize: 11, weight: .semibold), muted)
    NSGraphicsContext.restoreGraphicsState()
    rep.size = canvas
    image.addRepresentation(rep)
}
try image.tiffRepresentation!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
