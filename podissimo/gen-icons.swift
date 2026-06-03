#!/usr/bin/env swift
//
// gen-icons.swift
// Generates Rockbox-compatible icon strip BMPs using SF Symbols.
//
// Usage:  swift gen-icons.swift
// Output: ../rockbox-build/simdisk/.rockbox/icons/sf_icons.16x16.bmp
//         ../rockbox-build/simdisk/.rockbox/icons/sf_icons.22x22.bmp
//
// The BMP uses magenta (255,0,255) as the transparent-key colour that
// Rockbox's lcd_bitmap_transparent() masks out.
//
// Icon order must match enum themable_icons in apps/gui/icon.h exactly.

import AppKit
import Foundation

// ---------------------------------------------------------------------------
// Icon definitions — index must match themable_icons enum order
// ---------------------------------------------------------------------------
struct IconDef {
    let symbol: String   // SF Symbol name
    let name: String     // themable_icons name (for comments / debugging)
}

let icons: [IconDef] = [
    IconDef(symbol: "music.note",                           name: "Icon_Audio"),
    IconDef(symbol: "folder.fill",                          name: "Icon_Folder"),
    IconDef(symbol: "list.bullet",                          name: "Icon_Playlist"),
    IconDef(symbol: "chevron.right",                        name: "Icon_Cursor"),
    IconDef(symbol: "play.rectangle.fill",                  name: "Icon_Wps"),
    IconDef(symbol: "cpu",                                  name: "Icon_Firmware"),
    IconDef(symbol: "textformat",                           name: "Icon_Font"),
    IconDef(symbol: "globe",                                name: "Icon_Language"),
    IconDef(symbol: "doc.text",                             name: "Icon_Config"),
    IconDef(symbol: "puzzlepiece.extension.fill",           name: "Icon_Plugin"),
    IconDef(symbol: "bookmark.fill",                        name: "Icon_Bookmark"),
    IconDef(symbol: "slider.horizontal.3",                  name: "Icon_Preset"),
    IconDef(symbol: "text.insert",                          name: "Icon_Queued"),
    IconDef(symbol: "arrow.up.and.down",                    name: "Icon_Moving"),
    IconDef(symbol: "keyboard",                             name: "Icon_Keyboard"),
    IconDef(symbol: "chevron.left",                         name: "Icon_Reverse_Cursor"),
    IconDef(symbol: "questionmark",                         name: "Icon_Questionmark"),
    IconDef(symbol: "gear",                                 name: "Icon_Menu_setting"),
    IconDef(symbol: "bolt.fill",                            name: "Icon_Menu_functioncall"),
    IconDef(symbol: "chevron.right",                        name: "Icon_Submenu"),
    IconDef(symbol: "gearshape.fill",                       name: "Icon_Submenu_Entered"),  // Settings in root menu
    IconDef(symbol: "mic.fill",                             name: "Icon_Recording"),
    IconDef(symbol: "speaker.wave.2.fill",                  name: "Icon_Voice"),
    IconDef(symbol: "gearshape",                            name: "Icon_General_settings_menu"),
    IconDef(symbol: "internaldrive",                        name: "Icon_System_menu"),
    IconDef(symbol: "play.circle.fill",                     name: "Icon_Playback_menu"),
    IconDef(symbol: "display",                              name: "Icon_Display_menu"),
    IconDef(symbol: "tv",                                   name: "Icon_Remote_Display_menu"),
    IconDef(symbol: "antenna.radiowaves.left.and.right",    name: "Icon_Radio_screen"),
    IconDef(symbol: "folder.fill",                          name: "Icon_file_view_menu"),  // Files in root menu
    IconDef(symbol: "waveform",                             name: "Icon_EQ"),
    IconDef(symbol: "cube.fill",                            name: "Icon_Rockbox"),
]

// ---------------------------------------------------------------------------
// Magenta (255,0,255) is Rockbox's transparent-colour convention.
// ---------------------------------------------------------------------------
let BG    = NSColor(red: 1, green: 0, blue: 1, alpha: 1)   // magenta = transparent key
let WHITE = NSColor.white

// ---------------------------------------------------------------------------
// Render an icon strip and write it as a 24-bit BMP.
// ---------------------------------------------------------------------------
func generateStrip(iconW: Int, iconH: Int, symbolPt: CGFloat,
                   weight: NSFont.Weight = .medium) -> Data {
    let stripW = iconW
    let stripH = iconH * icons.count

    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: stripW,
        pixelsHigh: stripH,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .calibratedRGB,
        bytesPerRow: stripW * 4,
        bitsPerPixel: 32
    ) else {
        fputs("Error: could not create bitmap rep\n", stderr)
        exit(1)
    }

    guard let ctx = NSGraphicsContext(bitmapImageRep: rep) else {
        fputs("Error: could not create graphics context\n", stderr)
        exit(1)
    }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = ctx
    let cg = ctx.cgContext

    cg.setFillColor(BG.cgColor)
    cg.fill(CGRect(x: 0, y: 0, width: stripW, height: stripH))

    let symConfig = NSImage.SymbolConfiguration(pointSize: symbolPt, weight: weight)
        .applying(NSImage.SymbolConfiguration(hierarchicalColor: WHITE))

    for (i, def) in icons.enumerated() {
        let cgY = (icons.count - i - 1) * iconH
        let cellRect = CGRect(x: 0, y: cgY, width: iconW, height: iconH)

        cg.setFillColor(BG.cgColor)
        cg.fill(cellRect)

        guard let base = NSImage(systemSymbolName: def.symbol, accessibilityDescription: nil),
              let img  = base.withSymbolConfiguration(symConfig) else {
            fputs("Warning: symbol not found '\(def.symbol)' (\(def.name)) — leaving magenta\n", stderr)
            continue
        }

        let pad: CGFloat = 1.5
        let maxDim = CGFloat(iconW) - pad * 2
        let natural = img.size
        let scale   = min(maxDim / natural.width, maxDim / natural.height)
        let dw = natural.width  * scale
        let dh = natural.height * scale
        let dx = (CGFloat(iconW) - dw) / 2
        let dy = (CGFloat(iconH) - dh) / 2

        let cell = NSImage(size: NSSize(width: iconW, height: iconH))
        cell.lockFocus()
        img.draw(in: NSRect(x: dx, y: dy, width: dw, height: dh),
                 from: .zero, operation: .sourceOver, fraction: 1.0)
        WHITE.setFill()
        NSRect(x: 0, y: 0, width: iconW, height: iconH).fill(using: .sourceAtop)
        cell.unlockFocus()

        cell.draw(in: NSRect(x: 0, y: cgY, width: iconW, height: iconH),
                  from: .zero, operation: .sourceOver, fraction: 1.0)
    }

    NSGraphicsContext.restoreGraphicsState()

    // Flatten to 24-bit RGB, normalising background to exact magenta.
    guard let flat = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: stripW,
        pixelsHigh: stripH,
        bitsPerSample: 8,
        samplesPerPixel: 3,
        hasAlpha: false,
        isPlanar: false,
        colorSpaceName: .calibratedRGB,
        bytesPerRow: stripW * 3,
        bitsPerPixel: 24
    ) else {
        fputs("Error: could not create flat rep\n", stderr)
        exit(1)
    }

    guard let srcData = rep.bitmapData,
          let dstData = flat.bitmapData else {
        fputs("Error: could not access bitmap data\n", stderr)
        exit(1)
    }

    for y in 0..<stripH {
        for x in 0..<stripW {
            let srcOff = (y * stripW + x) * 4
            let dstOff = (y * stripW + x) * 3
            let g = srcData[srcOff + 1]
            if g < 128 {
                dstData[dstOff + 0] = 255
                dstData[dstOff + 1] = 0
                dstData[dstOff + 2] = 255
            } else {
                dstData[dstOff + 0] = 255
                dstData[dstOff + 1] = 255
                dstData[dstOff + 2] = 255
            }
        }
    }

    // Write BMP manually (24-bit RGB, top-down).
    let rowStride = (stripW * 3 + 3) & ~3
    let pixelDataSize = rowStride * stripH
    let fileSize = 54 + pixelDataSize

    var bmpData = Data(count: fileSize)
    bmpData.withUnsafeMutableBytes { ptr in
        let b = ptr.baseAddress!.assumingMemoryBound(to: UInt8.self)
        func w16(_ off: Int, _ v: UInt16) { b[off] = UInt8(v & 0xFF); b[off+1] = UInt8(v >> 8) }
        func w32(_ off: Int, _ v: Int32)  {
            let u = UInt32(bitPattern: v)
            b[off]=UInt8(u&0xFF); b[off+1]=UInt8((u>>8)&0xFF)
            b[off+2]=UInt8((u>>16)&0xFF); b[off+3]=UInt8((u>>24)&0xFF)
        }
        b[0] = 0x42; b[1] = 0x4D
        w32(2, Int32(fileSize))
        w32(6, 0)
        w32(10, 54)
        w32(14, 40)
        w32(18, Int32(stripW))
        w32(22, Int32(-stripH))
        w16(26, 1)
        w16(28, 24)
        w32(30, 0)
        w32(34, Int32(pixelDataSize))
        w32(38, 2835); w32(42, 2835)
        w32(46, 0); w32(50, 0)
        for row in 0..<stripH {
            let srcRow = row * stripW * 3
            let dstRow = 54 + row * rowStride
            for col in 0..<stripW {
                b[dstRow + col*3 + 0] = dstData[srcRow + col*3 + 2]  // B
                b[dstRow + col*3 + 1] = dstData[srcRow + col*3 + 1]  // G
                b[dstRow + col*3 + 2] = dstData[srcRow + col*3 + 0]  // R
            }
        }
    }
    return bmpData
}

// ---------------------------------------------------------------------------
// Output paths relative to this script's location
// ---------------------------------------------------------------------------
let podissimoDir = URL(fileURLWithPath: #file)
    .deletingLastPathComponent()   // podissimo/
let iconsDir = podissimoDir.appendingPathComponent("build/simdisk/.rockbox/icons")

struct Strip {
    let iconW: Int
    let iconH: Int
    let symbolPt: CGFloat
    let filename: String
}

let strips: [Strip] = [
    Strip(iconW: 16, iconH: 16, symbolPt: 11,  filename: "sf_icons.16x16.bmp"),
    Strip(iconW: 22, iconH: 22, symbolPt: 15,  filename: "sf_icons.22x22.bmp"),
]

for strip in strips {
    let data = generateStrip(iconW: strip.iconW, iconH: strip.iconH, symbolPt: strip.symbolPt)
    let outURL = iconsDir.appendingPathComponent(strip.filename)
    do {
        try data.write(to: outURL, options: .atomic)
        print("Written \(icons.count) icons @ \(strip.iconW)×\(strip.iconH) → \(outURL.path)")
    } catch {
        fputs("Error writing \(strip.filename): \(error)\n", stderr)
        exit(1)
    }
}
