# eks-node-viewer-py

A terminal view of Kubernetes node allocation, inspired by [eks-node-viewer](https://github.com/awslabs/eks-node-viewer). Each bar layers live usage, pod requests and free space against the node's allocatable capacity, with pod limits alongside

```
demo  4 nodes  pods: 1 pending, 4 running, 4 bound  17:35:34
cpu ██████████▒▒▒▒▒░░░░░░░░░░░░░░░░░░░░░░░░░  use   26% | req   38% | lim   69%  4.1 | 6.0 | 11.0 of 15.8 cores
mem █████████████████!!!░░░░░░░░░░░░░░░░░░░░  use   50% | req   44% | lim   97%  31.0 | 27.0 | 60.0 of 62.0 Gi
█ used  ▒ requested, unused  ▓ cpu burst  ! mem burst  ░ free
live usage covers 3 of 4 nodes

NODE                                                                 USE / REQ    LIM
ip-10-0-1-11.us-east-1.compute.internal  cpu ██████▒▒▒▒░░░░░░░░░░   28% /  51%   153%                             1/58 pods  Ready
                                         mem ███████▒▒▒▒░░░░░░░░░   33% /  53%  133%!                 m6i.xlarge  us-east-1a  spot
ip-10-0-1-12.us-east-1.compute.internal  cpu █████▓▓▓▓▓▓▓▓░░░░░░░   64% /  26%    51%                             2/58 pods  Ready
                                         mem █████!!!!!!!░░░░░░░░   60% /  27%  160%!            m6i.xlarge  us-east-1a  on-demand
ip-10-0-1-13.us-east-1.compute.internal  cpu ███▒▒▒▒▒▒▒▒▒▒▒▒░░░░░   12% /  75%    75%                    1/58 pods  Ready,Cordoned
                                         mem ███████████████████!  106% /  94%   100%                       m6i.xlarge  us-east-1a
ip-10-0-1-14.us-east-1.compute.internal  cpu ░░░░░░░░░░░░░░░░░░░░   n/a /   0%     0%                          0/58 pods  NotReady
                                         mem ░░░░░░░░░░░░░░░░░░░░   n/a /   0%     0%                       m6i.xlarge  us-east-1a
```

## Setup

```sh
curl -fsSL --create-dirs -o ~/.local/bin/eks-node-viewer-py https://github.com/notAunty/eks-node-viewer-py/releases/latest/download/eks-node-viewer-py && chmod +x ~/.local/bin/eks-node-viewer-py
```

If the command is not found afterwards, add `~/.local/bin` to your `PATH` and open a new terminal:

```sh
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

Needs `kubectl` and Python 3.9+, which on macOS comes with Apple's Command Line Tools (`xcode-select --install`). Live usage also needs [metrics-server](https://github.com/kubernetes-sigs/metrics-server) in the cluster. Run the install command again to upgrade

## Usage

```sh
eks-node-viewer-py                                   # live view, q or Ctrl-C to exit
eks-node-viewer-py --once --context staging          # print once
eks-node-viewer-py --sort mem-use --interval 10
eks-node-viewer-py --extra-labels karpenter.sh/nodepool,team
```

| Flag | Meaning |
| --- | --- |
| `--context` | kubeconfig context, defaults to the current one |
| `--interval` | seconds between refreshes, default 5 |
| `--once` | print once and exit, implied when output is piped |
| `--sort` | `name`, or `cpu-` / `mem-` followed by `use`, `req` or `lim`, highest first |
| `--extra-labels` | comma-separated node label keys to display |

## Reading the bars

| Glyph | Meaning |
| --- | --- |
| `█` | usage within requests |
| `▒` | requested but unused |
| `▓` | CPU usage above requests. CPU is compressible, so this is informational |
| `!` | memory usage above requests, which risks eviction or an OOM kill |
| `░` | free |

- The full bar is allocatable capacity, not total instance capacity
- Memory limits above 100% are marked `135%!`, amber at first and red from 150%. CPU limits above 100% are not flagged
- Containers without a request or limit count as zero, as in `kubectl describe node`. A low `LIM` can therefore hide containers with no limit at all
- Completed and failed pods are excluded. Pending pods count towards a node only once scheduled to it
- Without metrics, usage reads `n/a` and the bars show requests only. If only some nodes report, cluster usage is a lower bound and the header says so
- When nodes do not fit in the live view, the rest are counted at the bottom

## Development

Uses [uv](https://docs.astral.sh/uv/)

```sh
uv venv && uv pip install -e . ruff
source .venv/bin/activate
python -m unittest discover -s tests
ruff format . && ruff check .
./build.sh    # writes the standalone dist/eks-node-viewer-py
```
