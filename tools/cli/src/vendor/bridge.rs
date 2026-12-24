//! Application-side link wrappers for vendor-owned transfers.
//! The same static link selection serves C and Rust, including mixed apps.
//! Unmatched devices are routed through the unchanged SSRTOS SVC veneer.
use crate::{Fallible, Project};
use ss_config::vendor::{Bridge, VendorApi};
use std::collections::BTreeSet;

fn group(c: &Bridge) -> &'static str {
    let name = c.controller.as_str();
    if name.starts_with("GPIO") {
        "GPIO"
    } else if ss_config::routing::spi(name) {
        "SPI"
    } else if name.starts_with("I2C") {
        "I2C"
    } else {
        "UART"
    }
}
const ENTRIES: &[(&str, &str, &str, &str)] = &[
    (
        "GPIO",
        "gpio_read",
        "uint32_t pin, uint32_t *level",
        "pin, level",
    ),
    (
        "GPIO",
        "gpio_write",
        "uint32_t pin, uint32_t level",
        "pin, level",
    ),
    ("UART", "uart_send_try", "uint32_t byte", "byte"),
    ("UART", "uart_receive_try", "uint32_t *byte", "byte"),
    (
        "SPI",
        "spi_transfer",
        "uint32_t cs, uint32_t tx, uint32_t *rx",
        "cs, tx, rx",
    ),
    (
        "SPI",
        "spi_transfer_word",
        "uint32_t cs, uint32_t tx, uint32_t *rx",
        "cs, tx, rx",
    ),
    (
        "I2C",
        "i2c_read",
        "uint32_t address, uint32_t reg, uint32_t *value",
        "address, reg, value",
    ),
    (
        "I2C",
        "i2c_write",
        "uint32_t address, uint32_t reg, uint32_t value",
        "address, reg, value",
    ),
];

fn spi_call(route: &Bridge, op: &str) -> String {
    let name = &route.controller;
    let (prefix, port) = if route.api == VendorApi::Hal {
        ("Hal", format!("&port_{name}"))
    } else {
        ("Ll", name.clone())
    };
    let guard = route.guard_cycles.unwrap_or_default();
    let count = if op == "spi_transfer" { 1 } else { 2 };
    let call = |gpio: &str, mask: u32| {
        format!("return Bridge_{prefix}Spi({port}, &failed_{name}, {gpio}, {mask}u, tx, rx, {count}u, {guard}u);")
    };
    if route.selects.is_empty() {
        return format!(
            "if (cs != 0u) {{ return SS_INVALID; }}\n            {}",
            call("NULL", 0)
        );
    }
    let mut code = String::from("switch (cs)\n            {\n");
    for &[cs, bank, pin] in &route.selects {
        let pad = format!("&GPIO{}->BSRR", char::from(b'A' + bank));
        code += &format!("                case {cs}u: {}\n", call(&pad, 1 << pin));
    }
    code += "                default: return SS_INVALID;\n            }";
    code
}

fn spi_source(v3: bool, routes: &[Bridge]) -> String {
    let mut out = String::new();
    for (api, stem, kind) in [
        (VendorApi::Hal, "Hal", "SPI_HandleTypeDef"),
        (VendorApi::Ll, "Ll", "SPI_TypeDef"),
    ] {
        if !routes.iter().any(|r| group(r) == "SPI" && r.api == api) {
            continue;
        }
        let exchange = if v3 {
            include_str!("spi_v3.c.in")
        } else {
            include_str!("spi_v1.c.in")
        };
        out += &format!("{exchange}\n{}\n", include_str!("spi.c.in"))
            .replace("@API@", stem)
            .replace("@TYPE@", kind)
            .replace("@HAL@", if api == VendorApi::Hal { "1" } else { "0" });
    }
    out
}

fn i2c_source(macros: bool, routes: &[Bridge]) -> String {
    let mut out = String::new();
    for (api, stem, kind) in [
        (VendorApi::Hal, "Hal", "I2C_HandleTypeDef"),
        (VendorApi::Ll, "Ll", "I2C_TypeDef"),
    ] {
        if (api == VendorApi::Hal && !macros)
            || !routes.iter().any(|r| group(r) == "I2C" && r.api == api)
        {
            continue;
        }
        out += &include_str!("i2c_v2.c.in")
            .replace("@API@", stem)
            .replace("@TYPE@", kind)
            .replace("@HAL@", if api == VendorApi::Hal { "1" } else { "0" });
    }
    out
}

fn operation(route: &Bridge, op: &str) -> String {
    let name = &route.controller;
    let hal = route.api == VendorApi::Hal;
    match group(route) {
        "GPIO" => {
            let pin = "(uint16_t)(1u << pin)";
            if op == "gpio_read" {
                let call = if hal {
                    "HAL_GPIO_ReadPin"
                } else {
                    "LL_GPIO_IsInputPinSet"
                };
                format!("*level = (uint32_t){call}({name}, {pin});\n            return SS_OK;")
            } else {
                let write = if hal {
                    format!(
                        "HAL_GPIO_WritePin({name}, {pin}, level ? GPIO_PIN_SET : GPIO_PIN_RESET);"
                    )
                } else {
                    format!("if (level) {{ LL_GPIO_SetOutputPin({name}, {pin}); }}\n            else {{ LL_GPIO_ResetOutputPin({name}, {pin}); }}")
                };
                format!("if (level > 1u) {{ return SS_INVALID; }}\n            {write}\n            return SS_OK;")
            }
        }
        "UART" => {
            let width = route.bits;
            let direction = route.direction;
            let args = if op == "uart_send_try" {
                "byte, NULL"
            } else {
                "0u, byte"
            };
            if hal {
                format!("static UART_HandleTypeDef port = {{ .Instance = {name} }};\n            return Bridge_HalUart(&port, ((1u << {width}) - 1u), {direction}u, {args});")
            } else {
                let function = if name == "LPUART1" {
                    "Bridge_LlLpUart"
                } else {
                    "Bridge_LlUart"
                };
                format!("return {function}({name}, ((1u << {width}) - 1u), {direction}u, {args});")
            }
        }
        "SPI" => spi_call(route, op),
        _ => {
            let args = if op == "i2c_write" {
                "value, NULL"
            } else {
                "0u, value"
            };
            // Read and write must share the same per-controller fault latch.
            if hal {
                format!("return Bridge_HalI2c(&port_{name}, &failed_{name}, address, reg, {args});")
            } else {
                format!("return Bridge_LlI2c({name}, &failed_{name}, address, reg, {args});")
            }
        }
    }
}

pub(super) fn source(p: &Project, routes: &[Bridge]) -> Fallible<String> {
    let chip = p.chip()?;
    let v = p
        .hardware
        .vendor
        .as_ref()
        .ok_or("SS513 no vendor selection")?;
    let family = v
        .family_name_for(&p.hardware)
        .ok_or("SS513 no vendor family")?;
    let thread = routes.first().ok_or("SS513 empty bridge")?.thread;
    let mut headers = BTreeSet::new();
    let mut code = String::new();
    let mut state = String::new();
    if matches!(chip.driver, "f407" | "f103") {
        headers.insert("#define SS_UART_LEGACY 1".to_owned());
    }
    let i2c_macros = matches!(chip.driver, "c031" | "c071");
    if i2c_macros {
        headers.insert("#define SS_I2C_MACROS 1".to_owned());
    }
    let v3 = chip.driver == "h743";
    if v3 {
        headers.insert("#define SS_SPI_V3 1".to_owned());
    }
    for r in routes {
        let ip = group(r);
        let hal = r.api == VendorApi::Hal;
        let header_ip = if !hal && r.controller == "LPUART1" {
            "LPUART"
        } else {
            ip
        };
        headers.insert(format!(
            "#define SS_ROUTE_{}_{header_ip} 1",
            if hal { "HAL" } else { "LL" }
        ));
        if hal {
            headers.insert(format!("#include \"{family}_hal.h\""));
        } else {
            let module = if header_ip == "UART" {
                "usart".to_owned()
            } else {
                header_ip.to_ascii_lowercase()
            };
            headers.insert(format!("#include \"{family}_ll_{module}.h\""));
        }
        if ip == "SPI" {
            let name = &r.controller;
            state += &format!("static uint8_t failed_{name};\n");
            if hal {
                state += &format!(
                    r#"static SPI_HandleTypeDef port_{name} = {{
    .Instance = {name},
    .Init = {{.Mode = SPI_MODE_MASTER, .Direction = SPI_DIRECTION_2LINES,
             .DataSize = SPI_DATASIZE_8BIT, .NSS = SPI_NSS_SOFT,
             .CRCCalculation = SPI_CRCCALCULATION_DISABLE}},
    .State = HAL_SPI_STATE_READY
}};
"#
                );
            }
        }
        if ip == "I2C" {
            let name = &r.controller;
            state += &format!("static uint8_t failed_{name};\n");
            if hal {
                state+=&format!("static I2C_HandleTypeDef port_{name} = {{ .Instance = {name}, .Init = {{ .AddressingMode = I2C_ADDRESSINGMODE_7BIT }}, .State = HAL_I2C_STATE_READY }};\n");
            }
        }
    }
    code += &state;
    for &(ip, op, signature, args) in ENTRIES {
        if !routes.iter().any(|r| group(r) == ip) {
            continue;
        }
        let prototype = format!("SsId id, {signature}");
        code+=&format!("extern SsResult __real_ss_driver_{op}({prototype});\nSsResult __wrap_ss_driver_{op}({prototype})\n{{\n    switch (id)\n    {{\n");
        for r in routes.iter().filter(|r| group(r) == ip) {
            code += &format!("        case {}u:\n        {{\n", r.device);
            if let Some((_, ptr)) = signature.split_once('*') {
                code+=&format!("            if ({ptr} == NULL || ((uintptr_t){ptr} & 3u) != 0u) {{ return SS_INVALID; }}\n");
            }
            let check = if ip == "GPIO" {
                format!(
                    "Bridge_CheckPin(pin, {}u)",
                    if op == "gpio_write" {
                        r.outputs
                    } else {
                        r.pins
                    }
                )
            } else {
                "Bridge_CheckOwner()".to_owned()
            };
            code+=&format!("            const SsResult guard = {check};\n            if (guard != SS_OK) {{ return guard; }}\n            {}\n        }}\n",operation(r,op));
        }
        code+=&format!("        default:\n            return __real_ss_driver_{op}(id, {args});\n    }}\n}}\n\n");
    }
    // Generate the same bounded sequence against each vendor's LL header.
    let ll = include_str!("ll_uart.c.in");
    let lp = ll
        .replace("LL_UART", "LL_LPUART")
        .replace("LL_USART_", "LL_LPUART_")
        .replace("Bridge_LlUart", "Bridge_LlLpUart");
    Ok(include_str!("bridge.c.in")
        .replace("@LL_UART@", &format!("{ll}\n{lp}"))
        .replace(
            "@INCLUDES@",
            &headers.into_iter().collect::<Vec<_>>().join("\n"),
        )
        .replace("@I2C@", &i2c_source(i2c_macros, routes))
        .replace("@SPI@", &spi_source(v3, routes))
        .replace("@THREAD@", &thread.to_string())
        .replace("@WRAPPERS@", &code))
}

pub(crate) fn link(p: &Project) -> Fallible<Vec<String>> {
    let Some(v) = &p.hardware.vendor else {
        return Ok(vec![]);
    };
    let routes = v.bridges(p)?;
    Ok(ENTRIES
        .iter()
        .filter(|(ip, ..)| routes.iter().any(|r| group(r) == *ip))
        .map(|(_, name, ..)| format!("-Wl,--wrap=ss_driver_{name}"))
        .collect())
}
