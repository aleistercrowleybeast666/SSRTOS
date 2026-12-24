"""G4 TIM1, TIM8 and TIM20. Compile only. Never enables a physical output."""
from argparse import ArgumentParser
import tomllib
from pathlib import Path
from arm_fixture import ROOT, build, command, need, suite, sha, tamper

SOURCE=ROOT/"tests/host/fixtures/g474-ch4n.ioc"


def one(path,key):
    template,owner={"standard":("minimal","blink"),
                    "protected":("protected_app","client")}[key]
    args=("new",path,template,"--ioc",SOURCE,"--enable","TIM1,TIM8,TIM20","--owner",owner)
    review=command(*args,"--preview")
    hw=tomllib.loads(review["hardware_toml"])
    devs={d["name"]:d["settings"] for d in hw["devices"]}
    need(set(devs)=={"TIM1","TIM8","TIM20"} and devs["TIM1"]["n_active_low"]==8,"fourth pair polarity")
    for s in devs.values():
        need(s["pwm"]==s["complementary"]==8 and s["deadtime_ticks"]==32,"CC4N plan")
    command(*args,"--review",review["review"])
    delta=command("import-ioc",SOURCE,path)
    need(not delta["changes"] and not delta["conflicts"],delta["conflicts"])
    target=path/"hardware.toml"
    before=target.read_text("utf8")
    for a,b,why in [("deadtime_ticks = 32","deadtime_ticks = 0","deadtime"),
                    ("n_active_low = 8","n_active_low = 4","polarity"),
                    ("PG3","PE2","alternate-function")]:
        need(a in before,a)
        target.write_text(before.replace(a,b,1 if a!="PG3" else -1),"utf8")
        command("validate",path,reject=why)
    target.write_text(before,"utf8")
    # The complementary and negative polarity masks occupy bits 12..15
    # of the fourth and sixth words in the per-instance plan.
    changes=[40*i+byte for i in range(3) for byte in (29,37)]
    row=build(path,{},("IP_ROUTES",changes,"native instance parameters mismatch"))
    row["mutations_rejected"]+=tamper(path,"PINS",[3,11,19,27,35,43],"pad table mismatch")
    row.update(ioc=sha(SOURCE),reimport=True,rejected=3)
    return row


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    suite(["standard","protected"],one,parser.parse_args().out,2)
