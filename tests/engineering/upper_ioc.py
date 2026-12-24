"""A new package must work in both the importer and the verification workflow."""
from argparse import ArgumentParser
from pathlib import Path
import tomllib
from arm_fixture import ROOT, build, command, need, suite, sha

SOURCE=ROOT/"tests/host/fixtures/h743-upper.ioc"
CONTROLS=("--ldo","--enable","GPIOK,UART8,SPI5,I2C4","--endpoints","I2C4=0x52")


def one(path,key):
    mode,template,owner={"native":("standard","minimal","blink"),
                         "protected":("protected","protected_app","client")}[key]
    status=command("assess",SOURCE,*CONTROLS)
    candidate=status[mode]["starter"]
    need(candidate["status"]=="PASS" and status["physical"]["status"]=="UNKNOWN","confused assessment")
    args=("new",path,template,"--ioc",SOURCE,*CONTROLS,"--owner",owner)
    review=command(*args,"--preview")
    hw=tomllib.loads(review["hardware_toml"])
    need(hw["pins"]=={"PJ8":"UART8_TX","PJ9":"UART8_RX","PK0":"SPI5_SCK","PK1":"SPI5_CS",
                      "PJ10":"SPI5_MOSI","PJ11":"SPI5_MISO","PH11":"I2C4_SCL","PH12":"I2C4_SDA",
                      "PK7":"GPIO_Output"},hw["pins"])
    command(*args,"--review",review["review"])
    delta=command("import-ioc",SOURCE,path,"--ldo")
    need(delta["has_baseline"] and not delta["changes"] and not delta["conflicts"],delta["changes"])
    row=build(path,{})
    row.update(assessed=True,reimport=True,enabled=CONTROLS[2].split(","),ioc=sha(SOURCE))
    return row


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    suite(["native","protected"],one,parser.parse_args().out,2)
