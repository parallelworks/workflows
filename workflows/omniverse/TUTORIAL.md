# From an airfoil study to Isaac Sim: an Omniverse tutorial

This tutorial starts with nothing on the cluster and ends with a 3D scene you explore
in your browser. It solves six airfoil designs, turns their results into a scene, and
opens the scene in Isaac Sim. You need no experience with any of the tools; three
terms are enough to follow it:

- **OpenFOAM** is an open-source flow solver. Here it computes the air flow around an
  airfoil, the cross-section of a wing.
- A **USD stage** is a 3D scene saved as files in the OpenUSD format. Its main file
  here is `study.usda`.
- **Isaac Sim** is the NVIDIA Omniverse application that opens the stage and renders
  it on a GPU. It is a robotics simulator; here it is only the viewer.

Three workflows do the work, and they share nothing but directories on the cluster:

```
Stage 1: doe-openfoam ──► case directories ──► Stage 2: usd-export ──► stage directory ──► Stage 3: omniverse desktop
```

| Stage | Workflow | What it does | Takes |
|---|---|---|---|
| 1 | [`doe-openfoam`](../doe-openfoam/README.md) | solves six airfoil designs | about 2 minutes |
| 2 | [`usd-export`](../usd-export/README.md) | turns the results into a stage | about 1 minute |
| 3 | [`omniverse` desktop](README-desktop.md) | opens the stage in Isaac Sim | about 2 minutes |

The first run of each stage on a cluster also installs its software, once: OpenFOAM
(about 5 minutes), the exporter's Python (about 2 minutes) and the Isaac Sim image
(11 GB).

## Before you start

- A cluster that is running, with an NVIDIA GPU, `singularity` or `apptainer`, and six
  free cores on its login node. All three stages run there, and Stage 1 solves three
  designs at a time on two cores each.
- This repository cloned, and the `pw` CLI signed in. Run the commands from the
  repository's root.
- Your cluster's URI, as `pw cluster ls` prints it, in place of `pw://<user>/<cluster>`
  in every command: `pw://jdoe/gpucluster`, not the bare name `gpucluster`.
- Starting Isaac Sim accepts NVIDIA's
  [Isaac Sim license](https://www.nvidia.com/en-us/agreements/enterprise-software/isaac-sim-additional-software-and-materials-license/).

Each command prints the `Slug` of the run it starts, which the next stage needs. Wait
for a run to complete before starting the next one: the platform shows its status, and
so does `pw workflows runs view <slug>`.

## Stage 1: solve the designs

```bash
pw workflows run "$PWD/workflows/doe-openfoam/yamls/general.yaml" -i '{
  "resource": "pw://<user>/<cluster>",
  "cluster": {"scheduler": false, "cores_per_case": 2},
  "doe": {"method": "sobol", "n_cases": 6, "max_parallel": 3, "mesh_scale": 1},
  "postprocessing": {"generate_images": false}
}'
```

The workflow picks six airfoils that differ in camber, thickness and angle of attack,
and solves them three at a time on two cores each, on a coarse mesh. Images are off
because Isaac Sim does the visualizing here.

The results are in `~/pw/jobs/<stage 1 slug>/cases` on the cluster, one directory per
design, `case_1` to `case_6`.

## Stage 2: turn the results into a stage

```bash
pw workflows run "$PWD/workflows/usd-export/yamls/general.yaml" -i '{
  "resource": "pw://<user>/<cluster>",
  "cluster": {"scheduler": false},
  "results": {"source": "~/pw/jobs/<stage 1 slug>/cases"},
  "stage": {"directory": "~/pw/omniverse/stages/tutorial"}
}'
```

The run ends with the notice `This run exported 6 designs`. The stage directory now
holds `study.usda`, the scene with the six designs on a grid, and one file per design
under `designs/`.

## Stage 3: open the stage in Isaac Sim

```bash
pw workflows run "$PWD/workflows/omniverse/yamls/general-desktop.yaml" -i '{
  "resource": "pw://<user>/<cluster>",
  "cluster": {"scheduler": false},
  "desktop": {"stage": "~/pw/omniverse/stages/tutorial"}
}'
```

The workflow starts a desktop session named `omniverse-<stage 3 slug>` on the cluster,
starts Isaac Sim in it, and completes when Isaac Sim's window is ready. The first start
on a node takes a few minutes longer.

Open the session from the platform's **Sessions** page. The desktop appears in your
browser with Isaac Sim showing the study: one panel per design, with the flow around
its airfoil colored by air speed, and a label giving the airfoil, its angle, and its
lift and drag.

### Finding your way around

| To | Do this |
|---|---|
| Zoom | scroll in the viewport |
| Move the view | drag with the middle mouse button |
| Look around | drag with the right mouse button |
| Center on one design | click it, then press `F` |
| Show pressure or turbulence instead of speed | click `World` in the **Stage** panel at the top right, then set `field` under **Variants** in the **Property** panel below it |

Nothing you do in Isaac Sim changes the files on the cluster.

## Clean up

The session keeps running, and holding the GPU, until you stop it:

```bash
pw sessions stop omniverse-<stage 3 slug>
```

Stages 1 and 2 leave nothing running. Their files stay on the cluster until you remove
`~/pw/omniverse/stages/tutorial` and `~/pw/jobs/<stage 1 slug>`.

## If a run fails

`pw workflows runs errors <slug> -o text` prints the reason. The one you are most likely
to meet is Stage 3 reporting that the GPU is out of memory: other processes hold it,
and `nvidia-smi` on the cluster shows which.

## Where to go next

- **Watch the designs arrive while the study is still solving**:
  [Following a study while it runs](../usd-export/README.md#following-a-study-while-it-runs).
- **See one design's flow as a 3D animation**: give
  `~/pw/omniverse/stages/tutorial/flow.usda` as the stage in Stage 3
  ([Following a stage](README-desktop.md#following-a-stage)).
- **Run Isaac Sim on a GPU compute node** instead of the login node:
  [On a compute node](README-desktop.md#on-a-compute-node).
- **Launch from the forms**: every key in the commands above is a field of that
  workflow's launch form, such as **Results directory**, **Stage directory** and
  **Stage to follow**.
