# Basic CUDA submission fixture

This is a small trained PyTorch model for verifying ML packaging, initialization,
resource allocation and actual GPU inference. It is not a competitive model.
Training uses a fixed synthetic dataset and runs on CPU during the image build.
Weights and training metrics are embedded under `/app/models`. Runtime does not
train or download anything.

The network takes six inputs (five public/own-hand claim features and one reserved
zero input), has a 16-unit hidden layer,
and predicts a synthetic suspicion score for challenge decisions. Placement uses
truthful rank groups. Every decision, including placement, executes the network
on CUDA. Initialization also runs a CUDA matrix multiplication and network
forward pass. CUDA availability is mandatory; lack of GPU causes initialization
to fail. JSON checkpoints report the device, framework/CUDA versions, weights
hash, self-test result and inference count. Model weights are loaded from the
image, not serialized in checkpoints.

Pinned dependency: PyTorch 2.6.0 with CUDA 12.4 from the official PyTorch wheel
index. Driver compatibility is verified by the real container test. The image
requests one CPU, 2 GiB RAM, 128 MiB scratch and one exclusive GPU with at least
1 GiB memory. The runtime reserves the whole physical device; this request is
not a hardware VRAM limit. Only the allocated GPU is exposed.

Build: `docker build --platform linux/amd64 -t bluff-ml .`
Use the official digest-based runtime for execution. The repository-root
`python evaluation/verify_docker.py` builds all images, checks the complete SDK
lifecycle with CUDA, then runs five randomized four-player games.
