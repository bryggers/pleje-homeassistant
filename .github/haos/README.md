# Check the published apps on Home Assistant OS

Under **Actions → Home Assistant OS → Run workflow**, select **pleje**
(default), **styr**, or **both**. The last option installs Pleje first and
then Styr on the same VM. A manual run needs no secrets or external Home
Assistant instance.

The Ubuntu runner boots the official amd64 OVA disk with UEFI and KVM.
The workflow pins the disk version and SHA-256. Home Assistant OS downloads
Core and Supervisor during first boot. The Supervisor installs the app
versions advertised by the public repositories, so the results follow
what a new user can install today. The log records the versions. Changing
branches selects the test code only.

The probe creates a temporary owner, finishes onboarding, adds each
repository through the app store, installs the app and starts it with
default options. It requests an Ingress session and follows the app's
redirect within that session. The response must be HTML with the app name
and test owner on the expected page (Pleje **Fällig**, Styr **Heute**).

Only the runner can reach the forwarded port. The job discards the VM
and keeps no guest logs, screenshots or disk images. A successful run
covers the server-rendered page. It does not exercise browser interactions,
the separate Home Assistant integration or pairing between apps.
