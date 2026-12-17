# GitLab

Your own [GitLab](https://about.gitlab.com/) on ACTIVATE: repositories, merge requests,
issues and CI/CD pipelines that run on your clusters.

## What you can do

- **Start a GitLab** on a cluster's login node, at a fixed address
  (`https://<subdomain>.<sessions domain>`). People sign in with their ACTIVATE account.
- **Run pipelines on the cluster**: on the login node, or on the compute nodes through
  SLURM. Your jobs run as you.
- **Share it.** Others sign in, create projects and push. Each of them adds runners of
  their own, so their jobs run as them, never as you.
- **Run pipelines on another cluster.** Runners can be added on any cluster. A user
  needs the session shared with them, not access to the GitLab's cluster.

**What to start** in the form has two choices: **Start GitLab**, for the one user who
owns it, and **Add my runners to a running GitLab**, for everyone else.

New to GitLab? Follow the [tutorial](tutorial/basic/README.md), about 30 minutes. For a
pipeline that runs an ACTIVATE workflow on several clusters, see
[a release that tests your code on every HPC system](tutorial/activate-workflow-demo/README.md).

## Start a GitLab

1. Launch with **Start GitLab** on the cluster that will host it. The defaults work:
   Singularity, the address `https://gitlab.<sessions domain>`, the data in `~/gitlab`.
2. Wait for the run to complete: three to six minutes the first time, two to four
   afterwards.
3. Open the session and sign in: with ACTIVATE once [it is set up](#sign-in-with-activate),
   or as `root` with the password in `<run directory>/.root_password`.
4. Create your projects in the group `<username>-ci`. Their pipelines run on your
   runners, on this cluster, as you.
5. To let others in, share the session with their group from the sessions page, or
   with `pw endpoints permissions grant --group <group> <session name>`.

GitLab runs until you delete the session (`pw endpoints delete <session name>`). The
data stay in the **Run directory**: launch again with the same one to continue.

Set **Endpoint name** to keep the session's name across restarts: runners on other
clusters then find the restarted GitLab by themselves. Delete the old session before
you start again.

## Adding your runners to someone else's GitLab

You need the GitLab's session shared with you, or with a group of yours, and a cluster
for your jobs: the GitLab's, or any other you can use.

1. Sign in to GitLab and create a project.
2. Create a personal access token: avatar → Edit profile → Access tokens → Add new
   token, **Legacy token**, scopes `api` and `create_runner`, expiry one day. Copy it.
3. Launch with **Add my runners to a running GitLab**:

   | Field | Value |
   |---|---|
   | Service host | the cluster your jobs run on |
   | GitLab address | the address in your browser |
   | ACTIVATE API key | only on a cloud cluster that is not the GitLab's (below) |
   | GitLab personal access token | the token from step 2 |
   | Project or group | the full path, namespace included: `jane/hpc-pipeline`, not `hpc-pipeline`. You must be a Maintainer of the project or an Owner of the group |

The run takes under a minute and leaves a status page as its session. From then on
your project's pipelines run on your cluster, as you, until you delete that session. A
later start on the same **Runner directory** needs no token. On the GitLab's own
cluster, launch again after the owner restarts GitLab.

### When your cluster is not the GitLab's

Your runners reach GitLab through the platform, as you, for as long as they run. That
needs a sign-in that lasts longer than the run:

| Your cluster | What to give |
|---|---|
| existing or managed | nothing: its login node is signed in as you |
| cloud | **ACTIVATE API key**: a key of yours from Account → Authentication → API keys |

- **The key acts as you on the whole platform**, and a job of your runners can read
  it. Let only people you would give the key to push to the project.
- **When the key expires, or the owner stops sharing the session**, the status page
  shows GitLab as not answering. Sharing again brings the runners back; after a new
  key, delete their session and launch again.
- **When the owner restarts GitLab**, your runners find it again if its session kept
  its name. Otherwise launch again.
- **The GitLab must have been started with this workflow as of December 2026.** The
  run tells you when it was not.

## Who runs a job

A runner runs every job **as the Linux user who started it**, with that user's files
and allocations, whoever pushed the commit. So runners are never shared: yours only
take jobs from your own projects.

| Who | The runners serve | Where they run |
|---|---|---|
| The owner (*Start GitLab*) | every project in the group `<username>-ci` (**Group of the runners**) | the GitLab's cluster |
| Everyone else (*Add my runners*) | one project or group of theirs | the cluster picked in the form |

Each gets the same two runners:

| Runner | Takes | Where the job runs |
|---|---|---|
| **shell** | untagged jobs and `tags: [shell]` | the login node |
| **SLURM** | `tags: [slurm]` | a compute node, as an `sbatch` job (through [Jacamar CI](https://gitlab.com/ecp-ci/jacamar-ci)) |

The [tutorial](tutorial/basic/README.md) shows how to write the jobs.

The owner's group is created on the first start, private. A project of the owner
outside it has no runners: move it into the group (Settings → General → Advanced →
Transfer project) or launch *Add my runners* for it.

## Working on a project together

Anyone who can push to a project runs jobs as the runners' owner. If Alice owns the
project and Bob can push, Bob's commit runs as Alice. To work together without that:

- Bob forks the project, adds his runners to the fork and works there, as himself.
- Bob opens a merge request. Alice reviews it, `.gitlab-ci.yml` included, and merges:
  only then does it run as her.
- Alice protects the branch and marks her runners **Protected** (Settings → CI/CD →
  Runners), so a branch pushed straight into the project runs nothing as her.

## Sign in with ACTIVATE

It needs no license. Set it up once per GitLab address:

1. **An organization admin registers the address as an application**, under
   Organization → Settings → Applications (the *OIDC Applications* preview): a **web**
   application, consent none, scopes `openid profile email`, redirect URI
   `https://<subdomain>.<sessions domain>/users/auth/openid_connect/callback` and
   post-logout redirect URI `https://<subdomain>.<sessions domain>/`. They give you its
   client ID and secret. Reserve the address too: `pw subdomains reserve <label>`.
2. **Save both under Account → Variables**: `GITLAB_CLIENT_ID` and
   `GITLAB_CLIENT_SECRET`, the latter with **Secret** on. The platform asks you to
   grant the secret on your first launch.
3. **Launch.** The login page gets an **ACTIVATE** button, and the session opens in a
   browser tab of its own, where the sign-in completes. A first sign-in creates the
   GitLab account; with **New users wait for approval** on, an administrator approves
   it under Admin → Users.

A launch without the two variables removes the button; the accounts stay. `root` is
for administration: its password is the one in the form, or the generated one in
`<run directory>/.root_password`, and applies only when the database is created.

## Git from the command line

`git` cannot pass the platform's sign-in, so it reaches GitLab through a tunnel to the
cluster, with an SSH key or a personal access token.

**With an SSH key**, registered once under avatar → Edit profile → SSH Keys:

```bash
pw forward -L 2222:localhost:2222 <cluster>     # in a terminal of its own; 2222 is the form's SSH port
git clone ssh://git@localhost:2222/<group>/<project>.git
```

**With a token** (a Legacy token with the `write_repository` scope) as the password,
through the HTTP port the run's log prints, which changes when GitLab restarts:

```bash
pw forward -L 8080:localhost:<HTTP port> <cluster>
git clone http://localhost:8080/<group>/<project>.git
```

From the cluster itself there is no tunnel: clone from `http://localhost:<HTTP port>`
or `ssh://git@localhost:<SSH port>`.

## Singularity or Docker

| | Singularity (default) | Docker |
|---|---|---|
| Runs | the official image rebuilt to run as you, with no root (`ghcr.io/parallelworks/gitlab:19.5.11-ee-rootless`) | the official image, as root (`gitlab/gitlab-ee:19.5.11-ee.0`) |
| Needs | `apptainer` or `singularity`, 1.8 GB | Docker, directly or through `sudo`, 5 GB |
| Run directory | all yours, on any filesystem | `config/`, `data/` and `logs/` belong to root |

Both need about 4 GB of free RAM (8 GB recommended). A run directory belongs to one
runtime. Singularity also works on hardened login nodes (a STIG image, FIPS mode, no
mount of the image file); the run's log says what it did.

## License

GitLab runs its Free tier without a license, which covers *Sign in with ACTIVATE* and
the runners. For Premium or Ultimate, paste the key into **GitLab license**: it is
applied once and remembered in the run directory. Under Docker, the `gitlab-ce` image
is the Community Edition and takes no license.

## Keeping the data across cluster restarts

A cloud cluster can come back with a fresh home. Attach a persistent disk to it, in
its definition or with `pw cluster attach-storage --cluster-uri pw://<user>/<cluster>
--storage-uri pw://<user>/<storage> --mount-point /gitlab`, and put **Run directory**
on it, for example `/gitlab/gitlab`. Added runners keep their registration the same
way: **Runner directory** on the disk, for example `/gitlab/runner-<username>`.

After the cluster is back, delete the stopped session (`pw endpoints delete <session
name>`) and launch again with the same run directory. Projects, pipelines, accounts
and runners are back in two to four minutes.

## How your tokens are kept from other users

Runners and `git` reach GitLab on ports of a login node that every user of the node
can connect to, and can take over once their owner lets go. So nothing that carries a
token connects to such a port directly:

- **In front of GitLab**, the owner's run holds the session's port for as long as the
  session lives and passes connections on only to a GitLab that runs as the owner.
- **In front of your runners**, your run starts a relay of its own that first checks
  who holds the port at the other end: the GitLab's owner on the GitLab's cluster,
  yourself on another cluster. Anyone else gets nothing.
- **If one of these stops**, what depended on it stops too: your runners, or the
  GitLab session.

What stays open: a user of a login node can connect to GitLab's web port there. They
arrive as an anonymous visitor, at the sign-in page.
