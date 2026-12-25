"""I2C class selection, input filters and duty ratio from IOC to final route words."""
import argparse
from pathlib import Path
from arm_fixture import suite,command,tamper
import ioc_start

LEGACY="I2C1.ClockSpeed=320000\nI2C1.DutyCycle=I2C_DUTYCYCLE_16_9\n"
FAST="I2C1.I2C_Speed_Mode=I2C_Fast\nI2C1.Speed=250\nI2C1.I2C_Rise_Time=140\nI2C1.I2C_Fall_Time=100\n"
FILTER="I2C1.I2C_Coeff_DF=2\nI2C1.Analog_Filter=I2C_ANALOGFILTER_DISABLE\n"
PLUS="I2C1.I2C_Speed_Mode=I2C_Fast_Plus\nI2C1.Speed=800\nI2C1.I2C_Rise_Time=60\nI2C1.I2C_Fall_Time=55\n"
CASES={"f103":("F103CB",LEGACY),"f407_p":("F407VE",LEGACY),
       "f401_p":("F401RE",LEGACY+FILTER),"f411_p":("F411RE",LEGACY+FILTER),
       "c031":("C031C6",FAST+FILTER),"g071":("G071RB",FAST+FILTER),
       "g474_p":("G474RE",FAST+FILTER),"h743_p":("H743ZI",PLUS+FILTER)}
for key,(part,settings) in CASES.items():
    board=["--endpoints","I2C1=0x3c"]
    if key.startswith("h743"):
        board+=["--ldo"]
    body="PB6.Signal=I2C1_SCL\nPB7.Signal=I2C1_SDA\n"+settings
    if key.startswith("g474"):
        body=body.replace("PB6","PB8").replace("PB7","PB9")
    ioc_start.CASES[key]=("STM32"+part+"T6",body,"USART2,I2C1",board)


def one(path,key):
    import tomllib
    result=ioc_start.one(path,key,True)
    project=path/"移植 工作区"/"示例 1"
    hw=project/"hardware.toml"
    text=hw.read_text("utf8")
    devices=tomllib.loads(text)["devices"]
    plan=next(d["settings"] for d in devices if d["name"]=="I2C1")
    settings=CASES[key][1]
    hz=320000 if LEGACY in settings else 800000 if PLUS in settings else 250000
    assert plan["speed_hz"]==hz
    if LEGACY in settings:
        assert plan["duty_cycle"]==16
    if FILTER in settings:
        assert plan["analog_filter"]==0 and plan["digital_filter"]==2
    negative=0
    if key in ("f407_p","f103"):
        for value in ["digital_filter = 1","analog_filter = 0"]:
            replaced=text.replace("duty_cycle = 16",value)
            assert text!=replaced
            hw.write_text(replaced,"utf8")
            command("validate",project,reject="FLTR")
            negative+=1
        hw.write_text(text,"utf8")
    if FILTER in settings:
        # The I2C device is the only native instance for legacy USART2
        # profiles. Compact ports can have an additional routed UART.
        if key in ("f401_p","f411_p","h743_p"):
            result["mutations_rejected"]+=tamper(project,"IP_ROUTES",[24,28,35,36],"native instance parameters mismatch")
    result.update(i2c=plan,negative=negative)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append")
    args=p.parse_args()
    suite(args.case or list(CASES),one,args.out,3)
