# CKA mock exam engine

A self-hosted practice simulator for preparing for the Certified Kubernetes Administrator exam. It uses a real Linux desktop with SSH, question navigation, a server-controlled timer, and post-submission scoring. Interactive review preserves the timed result while you practise corrections.

The [bundled mock](packs/mock-01/README.md) has 17 rephrased practice questions, a 120-minute timer and five SSH destinations backed by five nested Linux VMs on one Azure host. The generated lab plan prepares the guests and scores the attempt after submission. Use your own Azure subscription and access details. The checkout also includes a fictional two-item smoke test. This is an independent practice tool.

## Try it locally

Use a Linux machine with Docker and Buildx, Git, SSH tools, and Python 3.11 or newer. The UI and desktop build use selected files from a pinned CK-X checkout and retain its attribution.

```sh
mkdir -p .private/research
git clone https://github.com/sailor-sh/CK-X.git .private/research/CK-X
git -C .private/research/CK-X checkout --detach fef44a7f4421c144ad33db7635e18f7196b8f5b0
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python web/build.py
make desktop
demo=$(.venv/bin/python -m lab.demo)
.venv/bin/python -m simulator.server --demo "$demo"
```

Open `http://127.0.0.1:8765` on the operator machine. The server listens on loopback. For a remote operator machine, use an authenticated SSH local forward. Stop the server and remove the demo when finished.

```sh
.venv/bin/python -m lab.demo --close "$demo"
```

For automated checks, install Chromium with `.venv/bin/playwright install chromium` and the platform dependencies it reports. Run `make check` and `make web`.

## Deploy your own mock on Azure

Follow the [deployment guide](DEPLOY.md) to run the bundled mock or a pack you author. You supply your own Azure subscription, resource group, network restrictions and keys. The operator is responsible for Azure charges.

## Upstream and terms

This is a modified CK-X implementation with attribution. The [CK-X license](web/LICENSE) covers the reused material and its modifications. It includes a grant for personal, educational, research and non-production use and restrictions on hosted or commercial offerings. Each learner operates their own authorized environment.
