# FAQ / Întrebări frecvente

## English

**Can I install the ChatGPT plugin now?** Bridge is publicly installable. The complete HA Control source package and public ChatGPT listing are not yet available. Do not use a private deployment belonging to another user.

**Do I need particular sensors?** No. HA Control 3.3.0 checks transport and marks absent optional diagnostics as not configured. You can select your own entities after setup.

**Why is the connection not working?** Check local Core status, remote enablement, chosen endpoint, independent HTTPS reachability, and the dedicated token. Keep your local admin UI private. Do not reset unrelated credentials or post tokens in issues.

**Can I change YAML or restart HA?** Only if your own authorized HA Control and Bridge permissions allow the supported operation and you approve it locally. A write permission switch is not an unlimited shell.

**A write says uncertain or WRITE_UNVERIFIED.** Check actual state locally. Do not resend automatically. File Editor stop has a known unverified Supervisor result.

**Can I use a Raspberry Pi?** The manifest declares aarch64 and amd64. Hardware-specific and physical-device compatibility is not comprehensively tested.

## Română

**Pot instala direct pluginul ChatGPT?** Bridge este publică. Pachetul complet HA Control și listarea publică ChatGPT nu sunt încă disponibile.

**Trebuie să configurez senzori anume?** Nu. Senzorii opționali de diagnostic pot fi selectați ulterior. Lipsa lor nu blochează transportul.

**Nu se conectează.** Verifică Core local, activarea remote, endpointul HTTPS și tokenul dedicat. Verifică separat cele două conexiuni. Nu reseta credențialele care funcționează.

**Pot modifica YAML și reporni HA?** Da, pentru operațiile suportate, dacă permisiunile necesare sunt activate și aprobi fiecare cerere local.

**Rezultatul unei scrieri este incert.** Verifică efectul real în Home Assistant înainte să faci altă cerere. Oprirea File Editor are un rezultat neconfirmat cunoscut.

**Unde raportez o problemă?** Folosește [Issues](https://github.com/mirel2505/ha-control-bridge/issues) pentru probleme fără date sensibile. Nu posta tokenuri, chei, adrese private sau inventare reale. Pentru vulnerabilități consultă [SECURITY.md](../SECURITY.md).
