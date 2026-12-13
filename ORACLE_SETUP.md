# Publish Bharat Market Lab on Oracle Always Free (permanent, always-on, free)

## A. Create the account + VM (only you can do this part)
1. Sign up at https://cloud.oracle.com (needs email + card for identity check; Always Free resources are never charged).
2. Pick a home region near you (e.g. Mumbai or Hyderabad).
3. Menu → Compute → Instances → **Create instance**:
   - Image: **Ubuntu 24.04** (or 22.04)
   - Shape: **Ampere / VM.Standard.A1.Flex** (Always Free: up to 4 OCPU, 24 GB)
   - Add SSH key → paste this public key:
     ```
     ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMk6CHM1SPgJQgKlZixnTdbPBJxT2bmveW3uRZk16NNS bml-oracle
     ```
   - Networking: keep default VCN/Subnet (public IP assigned automatically)
4. Create. Copy the instance's **public IP**.

## B. What I do once you give me the IP
1. Copy the project to the VM over SSH.
2. Run `deploy_vm.sh`: installs Python, creates the venv, installs deps, creates the `.env` template, installs a systemd service (auto-restart, starts at boot), verifies `/api/status`.
3. Set up the Cloudflare Tunnel for a stable public URL (needs a tunnel token from your Cloudflare dashboard, or I can use a quick tunnel first).
4. Fill `.env` with your Dhan/SMTP credentials (you paste them in the VM's `.env`; never committed).

## C. Open ports (Oracle console)
Default security list allows SSH (22) only. Since the tunnel connects *outbound*, no inbound port is needed for the public site. If you instead want direct access, add an ingress rule for TCP 8810 in the VCN security list.

## Result
- Always-on: systemd restarts the app, VM runs 24/7 free.
- Public: Cloudflare Tunnel URL (stable with a named tunnel).
- Data persists on the VM disk (paper portfolio, caches).
