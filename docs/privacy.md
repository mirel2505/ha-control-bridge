# Privacy and data handling / Confidențialitate

This is technical information for the Bridge app and existing HA Control design, not a finalized privacy policy for a public hosted service.

- The Bridge is installed locally in Home Assistant. It has separate opt-in remote access and local administrator approval. It communicates only through configured routes and supports eligible, filtered data.
- The Bridge bearer token and Tailscale enrollment key are supplied by the administrator, not distributed in the code. App options and backups may contain sensitive data; treat them as confidential. Masking a password field is not evidence of encryption at rest.
- The current HA Control backend design encrypts connection credentials using a hosting runtime key and separates settings by account identity. Hosted recovery is separate from Home Assistant backup.
- Connecting to an authorized HA Control/ChatGPT service may transmit requested entity states, attributes, configuration projections and other selected data. Configure only the access you need. The external services and transport provider have their own applicable policies.
- Remove or disable remote access locally when not needed. Rotate tokens deliberately if compromised. Never share private pairing bundles. No personal data is required in a public GitHub issue; redact before sharing.
- No public hosted HA Control privacy policy or public plugin listing is asserted here. Those must be established before offering a public hosted service.

## Română

Bridge rulează local; accesul remote este opțional și necesită autentificare. Tokenurile sunt introduse de administrator, nu distribuite în cod. Opțiunile și backupurile pot include date sensibile. HA Control folosește stocare criptată pentru credențialele conexiunii și separă configurările prin identitatea contului; disponibilitatea depinde de infrastructura reală. Solicitările trimise printr-un serviciu conectat pot transmite datele eligibile cerute. Activează numai permisiunile necesare. Nu publica tokenuri, chei, date ale locuinței sau loguri neredactate. Acesta este un document tehnic, nu o politică finală de confidențialitate pentru un serviciu public găzduit.

See [security policy](../SECURITY.md).
