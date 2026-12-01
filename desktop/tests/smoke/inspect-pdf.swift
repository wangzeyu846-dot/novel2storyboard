// 仅开发验证：用系统 PDFKit 读实际输出并渲染，不随应用分发。
import Foundation
import AppKit
import PDFKit
import CoreGraphics

func fontDescriptor(_ dictionary: CGPDFDictionaryRef) -> CGPDFDictionaryRef? {
    var descriptor: CGPDFDictionaryRef?
    if CGPDFDictionaryGetDictionary(dictionary, "FontDescriptor", &descriptor) { return descriptor }
    var descendants: CGPDFArrayRef?
    if CGPDFDictionaryGetArray(dictionary, "DescendantFonts", &descendants), let descendants {
        var child: CGPDFDictionaryRef?
        if CGPDFArrayGetDictionary(descendants, 0, &child), let child { return fontDescriptor(child) }
    }
    return nil
}
func inspectFont(_ key: UnsafePointer<CChar>, _ object: CGPDFObjectRef, _ info: UnsafeMutableRawPointer?) {
    var dictionary: CGPDFDictionaryRef?
    guard CGPDFObjectGetValue(object, .dictionary, &dictionary), let dictionary, let info else { return }
    var base: UnsafePointer<CChar>?
    let hasBase = CGPDFDictionaryGetName(dictionary, "BaseFont", &base)
    var subtype: UnsafePointer<CChar>?
    _ = CGPDFDictionaryGetName(dictionary, "Subtype", &subtype)
    var embedded = false
    var mode = "缺少内嵌字体"
    if let descriptor = fontDescriptor(dictionary) {
        if !hasBase { _ = CGPDFDictionaryGetName(descriptor, "FontName", &base) }
        for name in ["FontFile", "FontFile2", "FontFile3"] {
            var stream: CGPDFStreamRef?
            if CGPDFDictionaryGetStream(descriptor, name, &stream) { embedded = true; mode = "字体文件" }
        }
    }
    if subtype.map({ String(cString: $0) }) == "Type3" {
        var glyphs: CGPDFDictionaryRef?
        if CGPDFDictionaryGetDictionary(dictionary, "CharProcs", &glyphs), let glyphs,
           CGPDFDictionaryGetCount(glyphs) > 0 { embedded = true; mode = "Type3 字形轮廓" }
    }
    let fonts = Unmanaged<NSMutableArray>.fromOpaque(info).takeUnretainedValue()
    fonts.add(["name": base.map { String(cString: $0) } ?? String(cString: key), "embedded": embedded, "mode": mode])
}
let arguments = CommandLine.arguments
guard arguments.count == 3 else { fatalError("请提供 PDF 和证据目录") }
let url = URL(fileURLWithPath: arguments[1])
let output = URL(fileURLWithPath: arguments[2], isDirectory: true)
guard let pdf = PDFDocument(url: url), let cg = CGPDFDocument(url as CFURL) else { fatalError("PDF 无法打开") }
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
var pages = [[String: Any]]()
let fonts = NSMutableArray()
for index in 0..<pdf.pageCount {
    guard let page = pdf.page(at: index) else { fatalError("PDF 缺页") }
    let bounds = page.bounds(for: .mediaBox)
    let image = page.thumbnail(of: NSSize(width: bounds.width * 2, height: bounds.height * 2), for: .mediaBox)
    guard let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
          let data = bitmap.representation(using: .png, properties: [:]) else { fatalError("页面渲染失败") }
    try data.write(to: output.appendingPathComponent("第\(index + 1)页.png"))
    let lines = page.selection(for: bounds)?.selectionsByLine().map { line -> [String: Any] in
        let rect = line.bounds(for: page)
        return ["text": line.string ?? "", "x": rect.minX, "y": rect.minY, "width": rect.width, "height": rect.height]
    } ?? []
    pages.append(["number": index + 1, "text": page.string ?? "", "width": bounds.width, "height": bounds.height, "lines": lines])
    if let cgPage = cg.page(at: index + 1), let dictionary = cgPage.dictionary {
        var resources: CGPDFDictionaryRef?, fontMap: CGPDFDictionaryRef?
        if CGPDFDictionaryGetDictionary(dictionary, "Resources", &resources), let resources,
           CGPDFDictionaryGetDictionary(resources, "Font", &fontMap), let fontMap {
            CGPDFDictionaryApplyFunction(fontMap, inspectFont, Unmanaged.passUnretained(fonts).toOpaque())
        }
    }
}
let result: [String: Any] = ["pageCount": pdf.pageCount, "pages": pages, "fonts": fonts,
    "title": pdf.documentAttributes?[PDFDocumentAttribute.titleAttribute] as? String ?? ""]
let data = try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
try data.write(to: output.appendingPathComponent("PDF核对.json"))
print("已渲染 \(pdf.pageCount) 页并提取正文和字体信息")
