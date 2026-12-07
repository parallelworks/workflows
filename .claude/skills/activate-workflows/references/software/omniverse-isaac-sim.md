# NVIDIA Omniverse: Isaac Sim in a container

> Learned building `workflows/omniverse` (2026-10-22 and 2026-10-23, an AWS GPU cluster: L4, driver
> 610.43.02, Docker 29 with the containerd image store, singularity-ce 4.4.2 in `--userns`
> mode). The workflow's README covers the design and the ecosystem; this file lists the
> facts and traps.

## Which image

- Every Omniverse application image under `nvcr.io/nvidia/omniverse/` (`kit`,
  `usd-composer`, `usd-viewer`, `kit-app-template`, `isaac-lab`) answers 401 to an
  anonymous pull: they need an NGC account. `nvcr.io/nvidia/isaac-sim` is public (tags
  `4.5.0`, `5.0.0`, `5.1.0`, `6.0.0` to `6.2.0.1` in 2026-10), and Isaac Sim is an
  Omniverse Kit application with the RTX renderer, PhysX and Replicator, so it is the one
  to showcase Omniverse without credentials. `6.2.0.1`: 10.7 GB compressed, 20 GB
  unpacked, 19 layers, multi-arch (amd64 and arm64 manifests).
- The container needs `ACCEPT_EULA=Y` (its `license.sh` refuses to start otherwise) and
  `PRIVACY_CONSENT` only to opt in to telemetry.

## Running it

- **The image's entrypoint is `runheadless.sh`, the WebRTC streaming server.** A
  `docker run <image> /isaac-sim/python.sh script.py` appends the command to that
  server's arguments: the "Isaac Sim Full Streaming App" loads, idles for ever, and the
  script never runs, with nothing in stdout. Always `--entrypoint /isaac-sim/python.sh`
  (the docs' `--entrypoint bash`). Singularity has no entrypoint problem:
  `singularity exec <sif> /isaac-sim/python.sh script.py`.
- The image user is `isaac-sim` (1234:1234) and `/isaac-sim` is mode 750, so another
  uid cannot even read it. Docker: run as the workflow user with `--group-add 1234`
  (group read access, the frames come out as the user's). Singularity: a `%post` with
  `chmod -R a+rX /isaac-sim` in the def file (`workflows/omniverse/isaac-sim.def`;
  `--fakeroot` build works on the AWS GPU cluster with the subuid range in place).
- Isaac Sim writes two places: `$HOME` (`.cache/ov` shader caches, `.nv`,
  `.nvidia-omniverse/logs`, `.local/share/ov`) and `/isaac-sim/kit/cache` (the shader
  database, `Failed to initialize rtx::shaderdb::ContextManager` when it cannot).
  Bind both from a directory in the install directory (`-e HOME=/cache -v
  <dir>:/cache -v <dir>/kit:/isaac-sim/kit/cache`; Singularity `--home <dir>:/cache
  --bind <dir>/kit:/isaac-sim/kit/cache`). The first render on a node compiles the RTX
  shaders for about 150 s before its first frame; with the caches in place the first
  frame takes about 5 s and startup about 30 s (Docker) to 50 s (Singularity over FUSE).
- `--network none` works for the built-in scene: nothing is fetched.
- **The hardened cloud image keeps `/var` on a 15 GB partition** (an AWS GPU cluster 2026-10-23, a
  fresh instance; the day before it had room): Docker's `data-root` and containerd's
  `root` both live there, so the workflow's free-space check refuses the 35 GB pull.
  With both stores empty, `root = "/home/containerd"` in `/etc/containerd/config.toml`
  (the commented default line), `"data-root": "/home/docker"` merged into
  `/etc/docker/daemon.json` (keep the `nvidia` runtime entry) and `systemctl restart
  containerd docker` moved them to the 160 GB `/home`; `docker info` then shows the new
  root and the check reads containerd's root from the config file.
- The NVIDIA NGX library (`libnvidia-ngx.so`) reaches neither container by default (the
  Docker toolkit's `all` capabilities and apptainer 1.3's `nvliblist.conf` both leave it
  out), so DLSS fails (`Failed to create NGX context`) and the real-time renderers come
  out speckled. Singularity: `--containlibs <host lib>` (the host path from
  `ldconfig -p`) puts it in `/.singularity.d/libs` the way `--nv` puts its own, which
  gives clean real-time frames; the omniverse workflow's `isaac-sim-gui.sh` and
  `omniverse-singularity/runtime.sh` add it when the host has the library and the
  runtime's list lacks it. **Not `--bind <host lib>:/.singularity.d/libs/libnvidia-ngx.so.1`**:
  that works under Apptainer 1.3 with setuid, and stops singularity-ce 4.4 in a user
  namespace before the container exists (`container creation failed: ... destination
  /.singularity.d/libs/libnvidia-ngx.so.1 doesn't exist in container`), which is how the
  launcher failed on its first run on an AWS GPU cluster (2026-12-07) after working on
  an A30 server. `--containlibs` was checked on both (singularity-ce 4.4.2 and 4.5.1,
  apptainer 1.3.4). On an A30 (no RT cores) Kit
  still warns that DLSS-RR is unsupported for that GPU. Without the library: `carb.settings.get_settings().set("/rtx/post/aa/op", 1)` (TAA) plus
  `rep.orchestrator.step(rt_subframes=32)` converges the lighting: clean frames at about
  0.5 to 1 s each at 1280x720 on an L4. Path tracing (64 spp, the OptiX denoiser, which
  is bound) is clean at 1 pass, about 2 s a frame.
- FIPS hosts: pass `OPENSSL_FORCE_FIPS_MODE=0` as for PhysicsNeMo
  (`software/physicsnemo.md`); the Kit Python did not need it for the render, but the
  variable is harmless.

## The 6.2 Python API

- `from isaacsim import SimulationApp`; `SimulationApp({"headless": True, "renderer":
  "RayTracedLighting" | "RealTimePathTracing" | "PathTracing", "width": W, "height":
  H})`. Every `omni.*` / `isaacsim.*` import comes after it.
- Scene: `isaacsim.core.experimental.objects` (`GroundPlane`, `Cube`, `Sphere`,
  `DistantLight`), `isaacsim.core.experimental.prims` (`RigidPrim`, `GeomPrim(...,
  apply_collision_apis=True)`), `isaacsim.core.experimental.materials.PreviewSurfaceMaterial`;
  `isaacsim.core.experimental.utils.app.play()`; `SimulationManager.set_physics_dt`.
  `RigidPrim.get_world_poses()` returns Warp arrays (`.numpy()` before indexing);
  `set_velocities(linear_velocities=[[x, y, z]])` after `play()`. **Create a `RigidPrim`
  view before `play()` when the scene authors `physics:velocity`** (verified 2026-10-23,
  the AWS GPU cluster): wrapping the bodies once the simulation runs zeroes their velocities (the
  thrown ball of the fracture scene stopped after three physics steps and fell
  straight down); created before play, the authored throw survives. Writing poses back
  into USD during play (`with use_backend("usd"): set_world_poses(...)`) leaves plain
  rigid bodies alone but tears an articulation apart (the snapshot bullet below).
- Capture: `rep.functional.create.camera(position, look_at, look_at_up_axis, focal_length)`,
  `rep.create.render_product(cam, (W, H))`, `DiskBackend` + `BasicWriter(rgb=True)`
  (writes `rgb_NNNN.png` and a `metadata.txt`), `rep.orchestrator.step(rt_subframes,
  delta_time=1/fps, pause_timeline=False)` advances the timeline (and PhysX) by
  `delta_time` per capture, verified by logging `omni.timeline` time and a falling
  body's height. Moving a prim: `rep.functional.modify.pose(prim,
  position_value=..., look_at_value=..., look_at_up_axis=...)` (not `position=`).
- `isaacsim.core.experimental.utils.stage.create_new_stage()` /
  `omni.usd.get_context().open_stage(path)`; a user stage's bounds from
  `UsdGeom.BBoxCache(...).ComputeWorldBound(stage.GetPseudoRoot())`.

- **Snapshots of a running simulation**: `stage.Export()` writes the bodies' *initial*
  poses: PhysX keeps the live ones in its buffers (`/physics/updateToUsd` makes it write
  them to USD every step, PhysX only) and Newton writes them to Fabric
  (`omni:fabric:worldMatrix`), never to USD. Writing the poses into the live stage
  yourself (`RigidPrim.set_world_poses` under `use_backend("usd")`) tears an
  articulation's links off their joints (the pendulum's shoulder and elbow "broke" and
  the links fell; verified 2026-10-26). What works for both engines: export, open the
  flattened file as a stage of its own, write the view's world poses into it
  (`MakeMatrixXform`, parents first) and save (`workflows/omniverse/app/kitrun.py`, `simulate`).
- **Newton refuses loose joints**: a joint whose bodies are not inside an articulation
  (`ArticulationRootAPI` on an ancestor) makes `isaacsim.physics.newton` fail its stage
  initialization ("Found N joint(s) not belonging to any articulation"); the simulation
  manager logs a *warning* and plays on with nothing moving, so a run passes with
  static poses. Check `isaacsim.physics.newton.acquire_stage().initialized` after play,
  and refuse fractured meshes (bonds between free bodies) under Newton up front
  (verified 2026-10-26 with the wall: 57 loose joints).
- **Joints that broke**: `physics:jointEnabled` does not change and no break event
  arrives in a headless run; compare each joint's two anchors (body pose × localPos,
  the world frame for an empty body rel) against where they started, and count a
  drift above a centimeter. A fixed-base robot placed away from the origin keeps its
  root joint's anchors apart by the placement, which is why the drift, not the
  distance, is the test (`workflows/omniverse/app/kitrun.py`, `watch_joints`).

## Scheduled jobs

- **A SLURM job gets one core by default, and Kit stalls on it** (verified 2026-10-23,
  the AWS GPU cluster, run pet-earwig): `task/affinity` pinned the render to core 0 (`Cpus_allowed_list:
  0`), `carb.tasking is likely stuck` repeated, Replicator logged `renderer failed to
  advance to the scheduled frame`, and the run sat at frame 1 for 17 minutes. Request
  cores ahead of the form's directives (`--cpus-per-task=8`, PBS `select=1:ncpus=8`;
  the workflow's `cluster.cpus` input), as the GPU request is composed.

## Physics engines (Isaac Sim 6.2)

- The image ships `isaacsim.physics.newton` (Newton 1.6.1, MuJoCo Warp) beside PhysX
  (`omni.physx` 110.4.4), but the python experience (`isaacsim.exp.base.python.kit`)
  does not enable it, so a standalone script gets PhysX. For Newton pass
  `extra_args=["--/exts/isaacsim.core.simulation_manager/default_engine=newton",
  "--enable", "isaacsim.physics.newton", "--enable", "isaacsim.physics.newton.tensors"]`
  to `SimulationApp` (the nut-and-bolt standalone example does), then
  `SimulationManager.get_active_physics_engine()` reports it;
  `SimulationManager.switch_physics_engine("newton")` switches before play. The GUI's
  `isaac-sim.newton.sh` is the same with PhysX disabled.
- Newton rejects bodies without mass or collision geometry, reversed joints and
  non-unit `metersPerUnit`; it is experimental and tested by NVIDIA on a handful of
  robots. The image's `/isaac-sim/skills/` directory holds NVIDIA's own agent skills
  (physics-simulation, physx-to-newton-conversion, urdf-mjcf-to-usd-conversion, ...),
  worth reading before guessing an API.

## Blast (destruction)

- **`omni.blast` is not in Kit 110's extension registry** (verified 2026-10-23: a
  headless `SimulationApp`, `sync_registry()`, `fetch_extension_versions("omni.blast")`
  returned no package in `kit/prod/default` nor `kit/prod/sdk`, and enabling it failed
  with "No versions of omni.blast"), nor in the image. Its documentation stopped at
  Kit 104 (2022). Destruction at run time therefore has no Kit extension here.
- **The Blast SDK builds from source on a cloud login node** (Rocky 9, gcc 11.5,
  cmake 3.31; `NVIDIA-Omniverse/PhysX`, `blast/`, BSD-3): `./setup.sh` pulls its
  dependencies through packman from NVIDIA's CDN with no account; `./build.sh
  --no-docker -r -t <target>` for `NvBlastGlobals`, `NvBlast`, `NvBlastTk`,
  `NvBlastExtAuthoring` (the default build relaunches in a docker container, and the
  test programs do not compile). gcc 11 needs `vla` dropped from `enablewarnings` and
  `class-memaccess`, `maybe-uninitialized` added to `disablewarnings` in
  `premake5.lua`, plus `<cstdio>` and `<limits>` includes in two sources. The SDK is
  built with the pre-C++11 ABI (`-D_GLIBCXX_USE_CXX11_ABI=0` for anything linking it).
  `workflows/omniverse/app/install-blast.sh` does all of that unattended on the login
  node (about eight minutes, verified 2026-10-23 inside a run) when the form asks to
  fracture a mesh of the user's; `app/fracture/` prefractures a mesh with the authoring library
  (Voronoi sites, `FractureTool`, `getBaseMesh` returns world-space triangles with
  the cut faces marked by the interior material id) and `make-scene.py` turns the
  chunks into rigid bodies joined by `PhysicsFixedJoint`s with `physics:breakForce`,
  so PhysX breaks them at run time without Blast's runtime.
- **Neither the USD joint nor PhysX's events tell a standalone script that a joint
  broke** (verified 2026-10-23): `physics:jointEnabled` stays as authored, and a
  `get_simulation_event_stream_v2().create_subscription_to_pop` listener for
  `SimulationEvent.JOINT_BREAK` (the way `omni.physx.demos`' JointBreakDemo does it)
  received nothing under a `SimulationApp` driven by `rep.orchestrator.step`, while the
  frames showed the wall shattering. Measure instead: wrap the joints' bodies in a
  `RigidPrim` view before play and, at the end, transform each joint's `localPos0`
  and `localPos1` by their bodies' poses; anchors more than a centimeter apart are the
  broken bonds (`app/examples/fracture/run.py`). It works for Newton too.
- A thin triangle-mesh ground lets fast rigid bodies through; the anchored bottom chunks
  of the wall sank 0.6 m. Collide with a `UsdGeom.Plane` (axis Z, `CollisionAPI`), as
  Isaac Sim's `GroundPlane` does, and keep the visible quad for looks only.

## Importers and converters

- `omni.kit.asset_converter` 6.1 (OBJ, STL, FBX, glTF) is in the image's extension
  cache, enabled with `isaacsim.core.experimental.utils.app.enable_extension`; the
  conversion is an async task (`create_converter_task(...).wait_until_finished()`,
  the `standalone_examples/api/omni.kit.asset_converter` example). URDF and MJCF come
  in through `isaacsim.asset.importer.urdf.URDFImporter(URDFImporterConfig(...)).import_urdf()`
  and the MJCF pair (`pip_prebundle` packages of those extensions; the config fields are
  documented in their `impl/config.py`). The URDF USD Converter (v0.3.2 in 6.2) writes
  the robot as `<name>/<name>.usda` referencing `payloads/base.usda` (the geometry) with
  a `Physics` variant set (`physics`, `physx`, `mujoco`, `none`) and **no selection**: a
  scene that references the file gets the shapes and no joints or rigid bodies until it
  selects a variant (`physics` is engine-neutral, `physx` adds `PhysxJointAPI`), on the
  referencing prim (`prim.GetVariantSets().GetVariantSet("Physics").SetVariantSelection`);
  verified 2026-10-26 when the built pendulum rendered as a static shape. `scipy` is not in the image's Python; `numpy`,
  `PIL` and `yaml` are, through `python.sh` only (the bare `kit/python/bin/python3` has
  no site packages on its path). `pxr` is not importable without Kit: a standalone USD
  script on the login node takes `pip install usd-core` in a venv.

## Animated scenes for RTX

Found building usd-export's `flow.usda` (particles moving through a solved flow field,
November 2026):

- RTX draws a `UsdGeom.Points` prim's spheres with texture coordinates of its own, so a
  per-point `st` into a colormap texture is ignored and every point takes one color. A
  `PointInstancer` whose prototypes are colored spheres (one per color band) with
  time-sampled `positions`, `protoIndices` and `invisibleIds` animates and colors per
  particle.
- `primvars:doNotCastShadows` (bool, constant) is Omniverse RTX's own switch to keep a
  prim out of shadows; thin tubes and particles otherwise speckle the surfaces under them.
- A Replicator camera (`rep.functional.create.camera`) has USD's default clipping range
  (1, 1e6) in stage units; for a model one unit across, anything nearer than 1 is cut
  away and the inside of the mesh shows black. Set `clippingRange` on the camera prim.
- The viewport's timeline follows the stage's time metadata on the layer Kit opened; an
  in-memory root over a file layer needs `startTimeCode`, `endTimeCode`,
  `timeCodesPerSecond` and `framesPerSecond` copied onto it (`stage-follow.py` does),
  and `omni.timeline.get_timeline_interface()` `set_looping(True)` and `play()` start it.
- Isaac Sim 6.2 on an A30 played the scene (about 1,600 instances, 45k tube faces) at
  about 19 frames a second in a 1280x720 viewport. The A30 has no RT cores, so treat it
  as a floor: Isaac Sim's system requirements call for RTX GPUs, which have them.

## The GUI in a platform desktop session

- **Isaac Sim's GUI needs an X server with the GLX extension, even though Kit renders
  with Vulkan.** Without it `isaac-sim.sh` dies about 25 s in: Xlib logs `extension
  "GLX" missing`, then a call to a null address from `libnvidia-eglcore.so` under
  `libcarb.graphics-vulkan.plugin.so` (verified 2026-10-23, AWS GPU cluster, driver
  610.43.02, when the platform's desktop sessions ran TigerVNC 1.14.1 without GLX).
  Desktop sessions have GLX since (verified 2026-11-19: the window opened and rendered
  the viewport at 43 to 52 fps on an A30). `app/isaac-sim-gui.sh` checks the display
  for GLX before starting Kit, with `ctypes` and `libX11.so.6` in the image's
  `/isaac-sim/kit/python/bin/python3` (the image has no `xdpyinfo`), and fails with a
  message where it is missing.
- **The workflow starts the session itself** (`app/desktop-session.sh`):
  `pw sessions create --type desktop --name omniverse-${PW_RUN_SLUG} --wait <resource>`
  from a plain step, which `pw` authenticates from the job's environment. Neither the
  session record nor the VNC server says which X display the session got: the
  desktop name TigerVNC reports through the session's socket is `user@host`, the VNC
  server's command line and environment carry no session id, and the agent's log line
  `Xvnc started display=N ... sessionId=<id>` is root-only on managed clusters
  (`pw agent logs`). On the login node the display is the one Xvnc of the user
  (`pgrep -x Xvnc`, `-auth` from its command line) that was not running before the
  create; two at once fail the run. `app/desktop-node.sh` starts the launcher on that
  display as the leader of a process session of its own (`setsid`), whose command line
  names the platform session, and writes Isaac Sim's exit status to a file when it
  ends; the step waits for Kit's `app ready` line (45 s on warm shader caches) or that
  file. `cancel.sh`, written first and run by the step's `cleanup:`, kills that process
  session (found by command line, TERM then KILL) and stops the platform session unless
  a marker file says Kit got ready. A cancel during start-up stopped the session
  within seconds (verified 2026-11-19); a run whose Isaac Sim died at start left no
  process, VNC server or session (verified 2026-12-04).
- **On a compute node the platform schedules the session** (`cluster.scheduler` in the
  form): `pw sessions create --environment <env> --param ...` submits the worker's
  scheduler job, the step reads `scheduling.workerId` and `scheduling.schedulerJobId`
  from the session's record, runs `desktop-node.sh` on the node through
  `pw ssh worker/<id>`, and takes as the session's display the Xvnc whose environment
  carries that job id (reference §12). Run on an AWS SLURM cluster 2026-12-07: the
  worker's display had GLX, the launcher started Kit on the node, and a failed, a
  canceled and a queued-then-canceled run each left no session, worker or job. The
  install directory, a followed stage and the run's directory must be on a file system
  the compute node shares. While the job waits, the step prints the queue once a
  minute; a cloud node that cannot be created keeps it waiting for the scheduler's
  resume timeout.
- **A renderer out of GPU memory keeps Kit alive and never ready**: `Out of GPU memory
  allocating resource`, `VkResult: ERROR_OUT_OF_DEVICE_MEMORY`, then
  `multiTickRateRender() returned null` every frame, with no `app ready` (a shared A30
  with 400 MB free, 2026-12-07; Kit takes GPU 0 whatever a second GPU has free). The
  desktop step fails a minute after the first such line with `nvidia-smi`'s table of
  the GPUs and who holds them, instead of at its 15 minute budget.
- **A driver newer than its loaded kernel module stops Kit at the GPU**, not at the
  window: the log repeats `Could not initialize NVML: return code 18
  (NVML_ERROR_LIB_RM_VERSION_MISMATCH)`, then `vkEnumeratePhysicalDevices failed. No
  physical device is found`, and Kit exits about 35 s in; `nvidia-smi` on the host says
  `Driver/library version mismatch` (an A30 server 2026-12-04, packages 580.196 over a
  loaded 580.178 after an unattended upgrade). Nothing in the workflow can work around
  it: the module has to be reloaded or the node rebooted.
- **Kit takes the directories under its working directory for extension folders**
  and warns once for each (`Extensions config 'extension.toml' doesn't exist`), so a
  launcher started in a run's directory logs one warning per `logs/`, `tools/` and
  `workflows/`; harmless.
- **Stopping the session ends Isaac Sim**: Kit prints `X connection to :N broken` and
  exits within 5 s, and nothing of the container is left.
- **Reading a session's screen from the node**: `DISPLAY=:N XAUTHORITY=~/.vnc/xauth-N`
  with `ffmpeg -f x11grab -video_size WxH -i :N -frames:v 1 out.png` (no `xwd` to PNG
  converter on the host); `xdpyinfo -queryExtensions | grep GLX` checks the extension.
- The platform agent logs a GPU mode per desktop session (`software`, or
  `accelerated` through VirtualGL when the cluster allows it); Isaac Sim renders
  through Vulkan in its container and does not depend on it.
