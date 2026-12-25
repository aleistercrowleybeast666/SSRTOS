# QUADSPI read-only starter

This Protected example uses the native Rust QUADSPI driver. The C reader can submit and collect one asynchronous request. Only the soft real-time `nor` application has an exclusive grant for sector 0. It advances the controller in bounded steps during its own window. It cannot program or erase. The example requires an external W25Q64JV in single-device Bank 1 mode. Confirm the PCB, power, pull-ups and actual part before using it. No memory mapping, XIP or user-supplied opcodes are enabled.

```powershell
ss new sample serial_nor --mcu STM32G474RET6
ss validate sample
ss build sample
ss verify sample
ss assess sample
```

In SSStudio select **serial_nor** and the exact MCU. Recheck all six pins in the hardware page. Default routes are suggestions for the selected package. For a CubeMX project, select the IOC, enable only QUADSPI, reassess and select **Protected · QUADSPI / W25Q64JV**. On G4 the imported CubeMX name QUADSPI1 maps to the same controller. Keep any additional devices disabled until they have a separate owner. Review every IOC note and use the original project for any unconverted vendor-specific settings.

```powershell
ss assess board.ioc --enable QUADSPI
ss new imported serial_nor --ioc board.ioc --enable QUADSPI --preview
ss new imported serial_nor --ioc board.ioc --enable QUADSPI --review <digest>
```

The reader displays no flash contents. Inspect `s_periods`, `s_reads`, and `s_errors` in the reader application. Successful reads require a matching device ID, idle status, both halves on a 16-byte FIFO, and a current reply. A missing or incompatible device should produce errors while the reader continues to complete its periods. A completed build only qualifies the exact artifact. Physical operation on a new board requires a separate test.
