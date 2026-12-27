param([Parameter(Mandatory)][string] $Destination)
# The site, project guide and desktop UI use the same SVG. Render only its
# explicit geometric primitives so Windows builds need no external converter.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
[xml]$mark=Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $PSScriptRoot '../website/mark.svg')
$svg=$mark.DocumentElement
if($svg.GetAttribute('viewBox') -ne '0 0 128 128'){ throw 'Unexpected mark dimensions' }
$sizeUnits=128
$scale=8
$side=$sizeUnits*$scale
$source=[Drawing.Bitmap]::new($side,$side)
# New GDI+ bitmaps inherit the active monitor DPI. Pin pHYs in every PNG.
$source.SetResolution(96,96)
$sizes = @(16,24,32,48,64,128,256)
$icons = [Collections.Generic.List[byte[]]]::new()
$null=[IO.Directory]::CreateDirectory($Destination)
try {
    $canvas=[Drawing.Graphics]::FromImage($source)
    try {
        $canvas.SmoothingMode='AntiAlias'
        $canvas.PixelOffsetMode='Half'
        $canvas.ScaleTransform($scale,$scale)
        foreach ($shape in $svg.ChildNodes) {
            if ($shape.NodeType -ne 'Element') {continue}
            $color=$shape.GetAttribute('fill')
            if($color -notmatch '^#[0-9A-F]{6}$'){throw 'The mark must use solid sRGB fills'}
            $brush=[Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($color))
            try {
                switch ($shape.LocalName) {
                    'rect' {
                        if($shape.width -ne '128' -or $shape.height -ne '128'){throw 'Unexpected background'}
                        $diameter=2*[int]$shape.rx
                        $far=$sizeUnits-$diameter
                        $path=[Drawing.Drawing2D.GraphicsPath]::new()
                        try {
                            $path.AddArc(0,0,$diameter,$diameter,180,90)
                            $path.AddArc($far,0,$diameter,$diameter,270,90)
                            $path.AddArc($far,$far,$diameter,$diameter,0,90)
                            $path.AddArc(0,$far,$diameter,$diameter,90,90)
                            $path.CloseFigure()
                            $canvas.FillPath($brush,$path)
                        } finally { $path.Dispose() }
                    }
                    'polygon' {
                        [Drawing.PointF[]]$points=foreach($pair in $shape.points.Trim() -split '\s+'){
                            if($pair -notmatch '^[\d.]+,[\d.]+$'){throw "Bad coordinate $pair"}
                            $x,$y=$pair -split ','
                            [Drawing.PointF]::new([single]$x,[single]$y)
                        }
                        $canvas.FillPolygon($brush,$points)
                    }
                    default { throw "Unsupported geometric element $($shape.Name)" }
                }
            } finally { $brush.Dispose() }
        }
    } finally { $canvas.Dispose() }
    foreach($size in $sizes) {
        $bmp=[Drawing.Bitmap]::new($size,$size)
        $bmp.SetResolution(96,96)
        $graphics=[Drawing.Graphics]::FromImage($bmp)
        $mem=[IO.MemoryStream]::new()
        try {
            $graphics.InterpolationMode='HighQualityBicubic'
            $graphics.PixelOffsetMode='Half'
            $graphics.DrawImage($source,0,0,$size,$size)
            $bmp.Save($mem,[Drawing.Imaging.ImageFormat]::Png)
            $icons.Add($mem.ToArray())
        } finally {
            $mem.Dispose()
            $graphics.Dispose()
            $bmp.Dispose()
        }
    }
} finally { $source.Dispose() }
[IO.File]::WriteAllBytes((Join-Path $Destination 'logo.png'),$icons[5])
$binary=[IO.BinaryWriter]::new([IO.File]::Create((Join-Path $Destination 'studio.ico')))
try{
    $binary.Write([uint16]0)
    $binary.Write([uint16]1)
    $binary.Write([uint16]$sizes.Count)
    $offset=6+16*$sizes.Count
    for($i=0;$i -lt $sizes.Count;$i++){
        $binary.Write([byte]($sizes[$i]%256))
        $binary.Write([byte]($sizes[$i]%256))
        $binary.Write([uint16]0)
        $binary.Write([uint16]1)
        $binary.Write([uint16]32)
        $binary.Write([int]$icons[$i].Length)
        $binary.Write([int]$offset)
        $offset+=$icons[$i].Length
    }
    foreach($data in $icons){$binary.Write($data)}
} finally {$binary.Dispose()}
