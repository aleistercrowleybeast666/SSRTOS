param([Parameter(Mandatory)][string] $Destination)
# Draw the original SSStudio mark in a multi-resolution PNG/ICO container.
Add-Type -AssemblyName System.Drawing
$sizes = @(16,24,32,48,64,128,256)
$icons = [Collections.Generic.List[byte[]]]::new()
foreach($size in $sizes){
    $bmp=[Drawing.Bitmap]::new($size,$size)
    $graphics=[Drawing.Graphics]::FromImage($bmp)
    $pen=[Drawing.Pen]::new([Drawing.ColorTranslator]::FromHtml('#102630'),3.2)
    $pen.LineJoin=[Drawing.Drawing2D.LineJoin]::Round
    $brush=[Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#56e0c2'))
    $path=[Drawing.Drawing2D.GraphicsPath]::new()
    $mem=[IO.MemoryStream]::new()
    try {
        $graphics.SmoothingMode='AntiAlias'
        $graphics.ScaleTransform(($size/36.0),($size/36.0))
        $path.AddArc(1,1,18,18,180,90)
        $path.AddArc(17,1,18,18,270,90)
        $path.AddArc(17,17,18,18,0,90)
        $path.AddArc(1,17,18,18,90,90)
        $path.CloseFigure()
        $graphics.FillPath($brush,$path)
        $points=[Drawing.PointF[]]@(
            [Drawing.PointF]::new(26,9),[Drawing.PointF]::new(14,9),[Drawing.PointF]::new(9,14),
            [Drawing.PointF]::new(14,18),[Drawing.PointF]::new(22,18),[Drawing.PointF]::new(27,22),
            [Drawing.PointF]::new(22,27),[Drawing.PointF]::new(10,27)
        )
        $graphics.DrawLines($pen,$points)
        $graphics.DrawLine($pen,8,22,12,27)
        $graphics.DrawLine($pen,24,9,28,14)
        $bmp.Save($mem,[Drawing.Imaging.ImageFormat]::Png)
        $icons.Add($mem.ToArray())
    } finally {
        $mem.Dispose()
        $brush.Dispose()
        $pen.Dispose()
        $path.Dispose()
        $graphics.Dispose()
        $bmp.Dispose()
    }
}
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
