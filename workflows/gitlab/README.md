# GitLab

Your own [GitLab](https://about.gitlab.com/) on ACTIVATE: repositories, merge requests,
issues and CI/CD pipelines that run on your clusters.

## What you can do

- **Start a GitLab** on a cluster's login node. It is served at a fixed address,
  `https://<subdomain>.<sessions domain>`, and people sign in with their ACTIVATE
  account.
- **Run pipelines on the cluster**: on the login node, or on the compute nodes through
  SLURM. Your jobs run as you, with your files, cluster account and allocations.
- **Share it.** The people you share the session with sign in, create projects and
  push. Each of them who wants pipelines adds runners of their own, so their jobs run
  as them and never as you.
- **Run pipelines on another cluster.** Runners can be added on any cluster, not only
  the GitLab's. A user needs the session shared with them, not access to the GitLab's
  cluster.
- **Use `git` from your machine**, keep the data across cluster restarts, and add a
  GitLab license if you have one.

**What to start** in the form picks one of two things:

| What to start | Who launches it | What it does |
|---|---|---|
| **Start GitLab** | one user, the **owner** | starts GitLab and the owner's runners |
| **Add my runners to a running GitLab** | every other user, and the owner for more runners | starts runners of yours for one project or group of yours |

New to GitLab? The [tutorial](tutorial/basic/README.md) takes you from a new project to
pipelines on the login node and on the compute nodes, and shows how a job uses the
`pw` client to run on any system connected to your ACTIVATE account, in about 30
minutes. At home in GitLab already? In
[a release that tests your code on every HPC system](tutorial/activate-workflow-demo/README.md),
a release's pipeline runs an ACTIVATE workflow on several clusters at once.

## Start a GitLab

1. Launch the workflow with **Start GitLab** on the cluster that will host it. The
   defaults work: Singularity, the address `https://gitlab.<sessions domain>`, the data
   in `~/gitlab`.
2. Wait for the run to complete: three to six minutes the first time, while GitLab
   creates its database, two to four afterwards.
3. Open the session. Sign in with ACTIVATE once [it is set up](#sign-in-with-activate),
   or as `root` with the password in `<run directory>/.root_password`.
4. Create your projects in the group `<username>-ci`. Their pipelines run on your
   runners, on this cluster, as you.
5. To let others in, share the session with their group from the platform's sessions
   page, or with `pw endpoints permissions grant --group <group> <session name>`.

GitLab and its runners keep running until you delete the session, from the sessions
page or with `pw endpoints delete <session name>`. Everything is kept in the **Run
directory**: launch again with the same one and your projects, accounts and runners
are back.

The session is named `gitlab-<run slug>`. Set **Endpoint name** to give it the same
name on every run: runners that users added on other clusters then find a restarted
GitLab again by themselves. The workflow refuses to start while a session of that name
is listed, so delete the old one first.

## Adding your runners to someone else's GitLab

For every user who is not the owner, and for the owner's projects outside their group.

You need:

- the GitLab's session **shared with you** or with a group of yours, unless the GitLab
  is yours;
- **a cluster for your jobs**: the GitLab's, or any other you can use.

Then:

1. Sign in to GitLab and create a project.
2. Create a personal access token: avatar → Edit profile → Access tokens → Add new
   token, pick **Legacy token** (not a fine-grained one), tick the `api` and
   `create_runner` scopes and set the expiry to a day. GitLab shows the token once;
   copy it. Keep the expiry short: the platform keeps form values in the run's record.
3. Launch this workflow with **Add my runners to a running GitLab**:

   | Field | Value |
   |---|---|
   | Service host | the cluster your jobs run on |
   | GitLab address | the address in your browser, `https://<subdomain>.<sessions domain>` |
   | ACTIVATE API key | only on a cloud cluster that is not the GitLab's (*When your cluster is not the GitLab's*, below) |
   | GitLab personal access token | the token from step 2 |
   | Project or group | the full path of your project, namespace included (`jane/hpc-pipeline`, not `hpc-pipeline`), or of your group (`team-a`): everything after the GitLab address in the browser. You must be a Maintainer of the project or an Owner of the group |
   | Register a shell runner / a SLURM runner | as you need |

The run takes under a minute. It registers the runners for that project or group,
starts them as you and serves a status page as its session: which runners are up,
where jobs run, whether GitLab is reachable, the runner log. From then on your
project's pipelines run on your cluster, as you.

The runners keep running until you delete that session. A later start on the same
**Runner directory** needs no token. On the GitLab's own cluster, launch *Add my
runners* again after the owner restarts GitLab.

### When your cluster is not the GitLab's

The steps are the same. Your runners then reach GitLab through the platform, as you,
for as long as they run, so they need a sign-in that lasts longer than the run:

| Your cluster | What to give |
|---|---|
| existing or managed (connected through the ACTIVATE agent) | nothing: its login node is signed in as you |
| cloud | **ACTIVATE API key**: a key of yours from Account → Authentication → API keys |

Good to know:

- **The key acts as you on the whole platform**, and a job of your runners runs as you
  and can read it. Do not let anyone push to the project whom you would not give the
  key.
- **When the key expires, or the owner stops sharing the session**, the status page
  shows GitLab as not answering and the runners wait. Sharing again brings them back.
  After a new key, delete the runners' session and launch *Add my runners* again.
- **When the owner restarts GitLab**, your runners find it again if its session kept
  its name (the owner's **Endpoint name**). Otherwise launch *Add my runners* again.
- **The GitLab must be recent enough**: started with this workflow as of December
  2026, and its session must allow connections from scripts, which this workflow turns
  on (**Allow scripts to connect** in the session's share settings). The run tells you
  when either is missing.

## Who runs a job

A runner takes jobs from GitLab and runs them **as the Linux user who started it**,
with that user's files, cluster account and SLURM allocations, whoever pushed the
commit. So the workflow never shares a runner between users: yours only take jobs from
your own projects.

| Who | Started with | The runners serve | Where they run | Runner files |
|---|---|---|---|---|
| **The owner** | *Start GitLab* | every project of the group in **Group of the runners** (`<username>-ci` by default) | the GitLab's cluster | `<run directory>/runner/` |
| **Every other user**, and the owner for a project outside the group | *Add my runners to a running GitLab* | one project or group of theirs | the cluster picked in the form | **Runner directory** (`${HOME}/gitlab-runner`) |

Both start the same two runners, out of runner files only that user can read:

| Runner | Takes | Where the job runs |
|---|---|---|
| **shell** | untagged jobs, and `tags: [shell]` | the whole job on the login node |
| **SLURM** | `tags: [slurm]` | `before_script` and `script` inside an `sbatch` job on a compute node, through [Jacamar CI](https://gitlab.com/ecp-ci/jacamar-ci); sources, artifacts and `after_script` on the login node |

How to write the jobs — the shell runner with the `pw` client, the SLURM runner's
`SCHEDULER_PARAMETERS` and id token, artifacts, schedules, when pipelines start — is
steps 1 to 5 of the [tutorial](tutorial/basic/README.md). They apply to the owner's
runners and to added ones alike.

### The owner's group

The owner's runners are **group runners**: they take jobs from every project in the
group, new ones included, and from no project elsewhere in GitLab, so nothing outside
the group can run as the owner. Create your projects in the group. A project of yours
outside it, in your personal namespace (`<username>/<project>`) or in another group,
has no runners until you move it into the group (Settings → General → Advanced →
Transfer project) or launch *Add my runners to a running GitLab* for it.

The group is created on the first start, private. With *Sign in with ACTIVATE*
configured, the workflow makes the owner's GitLab account the group's Owner, creating
the account ahead of its first sign-in if needed. Without it, `root` owns the group.

Anyone who can push to a project in the group can run jobs as you. Share those
projects as carefully as your cluster account.

## Working on a project together

A project's pipelines run on the runners registered for it, as the user who started
them. If Alice owns the project and Bob can push to it, a commit of Bob's runs as
Alice, with whatever Bob put in `.gitlab-ci.yml`. To work together without that:

- Bob forks the project into his own namespace, adds his runners to the fork (*Add my
  runners*, with the fork's path) and works there. His pipelines run as him.
- Bob opens a merge request to Alice's project. Its pipeline runs in the fork, as Bob.
  Alice reviews the changes, `.gitlab-ci.yml` included, and merges. The pipeline on the
  merged branch runs as Alice, on code she approved.
- Alice protects the branch (Settings → Repository → Protected branches: Maintainers
  merge, no one pushes) and marks her runners protected (edit the runner under the
  group's Build → Runners, or the project's Settings → CI/CD → Runners, and tick
  **Protected**). They then only take jobs from protected branches, so a branch pushed
  straight into the project runs nothing as her.

Anyone can edit the pipelines this way; a change runs as the owner only once the owner
merges it.

## Signing in

With the two account variables of *Sign in with ACTIVATE* (below) set, users sign in
with their ACTIVATE account and need nothing else. GitLab's `root` account is for
administration. Its password is the one in the form, or the one the workflow generated
into `<run directory>/.root_password` (mode 600) when the form left it empty. The root
password is applied only when the database is created; change it in GitLab afterwards.

### Sign in with ACTIVATE

GitLab's OpenID Connect provider is in every edition, so this needs no license. The
workflow reads the application's client ID and secret from two **variables of your
ACTIVATE account**; the form has no field for them.

1. **An organization admin registers the GitLab address as an application**, once per
   address, and shares the client ID and the client secret with you. The application is
   registered for one exact redirect URI, built from the address the form's
   **Subdomain** sets: `https://<subdomain>.<sessions domain>/users/auth/openid_connect/callback`
   (`https://gitlab.activate.pw/users/auth/openid_connect/callback` with the default
   subdomain on activate.parallel.works; other platforms have other sessions domains).
   In Organization → Settings → Applications (behind the *OIDC Applications* preview
   of the account settings): a **web** application, consent none, scopes
   `openid profile email`, that redirect URI, and `https://<subdomain>.<sessions domain>/`
   as the post-logout redirect URI. The client secret is shown once when it is created;
   an admin can reveal it again. The same through the API:

   ```bash
   pw api -X POST organizations/<org>/oidc/apps --input - <<'EOF'
   {"name": "GitLab", "kind": "web", "consent": "none", "subjectType": "username",
    "scopes": ["openid", "profile", "email"],
    "redirectUris": ["https://<subdomain>.<sessions domain>/users/auth/openid_connect/callback"],
    "postLogoutRedirectUris": ["https://<subdomain>.<sessions domain>/"]}
   EOF
   pw api -X POST organizations/<org>/oidc/apps/<clientId>/secrets
   ```

   Reserve the subdomain too, so nobody else takes it: `pw subdomains reserve <label>`.
2. **Save the two values under Account → Variables**: `GITLAB_CLIENT_ID` with the
   client ID and `GITLAB_CLIENT_SECRET` with the client secret, the **Secret** toggle on
   for the latter. From a terminal: `pw variables --public -k GITLAB_CLIENT_ID --value
   pwapp_...` and `pw variables -k GITLAB_CLIENT_SECRET` (it prompts for the value and
   stores it as a secret). The workflow declares the variables it reads, so the platform
   asks you to grant it the secret on your first launch (`--trust` from the CLI).
3. **Launch.** GitLab's login page gets an **ACTIVATE** button and the session opens in
   a browser tab of its own, where the sign-in completes (it cannot inside the
   platform's embedded session view). The first sign-in creates the GitLab account
   (username = ACTIVATE username, email from the account). With **New users wait for
   approval** on, the account stays blocked until an administrator approves it under
   Admin → Users.

The provider is part of GitLab's configuration: a later run by a user without the two
variables removes the button, and the accounts it created stay. A run with only one of
them stops in preprocessing and says which is missing.

## Git from the command line

The address in your browser sits behind the platform's sign-in, which `git` cannot
pass, so `git` does not use `https://<subdomain>.<sessions domain>`. It talks to the
ports GitLab listens on inside the cluster, reached from your machine through a tunnel.
An ACTIVATE account has no GitLab password, so `git` signs in with an SSH key (no
password ever asked) or with a personal access token in place of a password.

**With an SSH key.** Once, register your key: print it with `cat ~/.ssh/id_ed25519.pub`
(`ssh-keygen -t ed25519` creates one), then in GitLab avatar → **Edit profile** →
**SSH Keys** → **Add new key**, paste it, **Add key**. Then, every time:

1. In a terminal of its own, open the tunnel and leave it running (Ctrl-C closes it;
   `git` then answers "Connection refused"):

   ```bash
   pw forward -L 2222:localhost:2222 <cluster>      # the form's SSH port, fixed
   ```

2. In a second terminal, work as with any repository:

   ```bash
   git clone ssh://git@localhost:2222/<group>/<project>.git
   cd <project>
   echo "a change" >> README.md
   git commit -am "Edit the README"
   git push
   ```

   The first clone asks whether to trust the host's fingerprint; answer yes. Every push
   starts a pipeline, as any commit does.

**With a personal access token.** Create one under avatar → **Edit profile** →
**Access tokens** → **Add new token**: a Legacy token with the `write_repository`
scope. Open the tunnel to GitLab's HTTP port instead, the one the run's log prints
(it changes when GitLab restarts), and clone over HTTP; `git` asks for your username
and, as the password, the token:

```bash
pw forward -L 8080:localhost:<HTTP port> <cluster>
git clone http://localhost:8080/<group>/<project>.git
```

The password prompt shows nothing while you paste. "Access denied" means the token did
not arrive intact; `git config --global credential.helper osxkeychain` (macOS) stores
it after one good paste.

**From the cluster itself** (a terminal, JupyterLab or any session on it) there is no
tunnel: `git clone http://localhost:<HTTP port>/<group>/<project>.git` with the token,
or `ssh://git@localhost:<SSH port>/...` with a key of the cluster account. Both
runtimes bind the two ports on the login node's loopback only. The runners talk to
GitLab over that loopback as well, so pipelines need no tunnel.

## Singularity or Docker

| Run container using | What runs | Needs |
|---|---|---|
| **Singularity** (default) | The official image rebuilt to run as **one unprivileged user** (`ghcr.io/parallelworks/gitlab:19.5.11-ee-rootless`, a SIF), as an Apptainer or Singularity instance that needs no root, subuid range or writable layer. Every service of the package (Puma, Sidekiq, Gitaly, PostgreSQL, Redis, nginx, GitLab's own SSH server) runs as you. If the login node cannot mount a SIF for an unprivileged user, the image is extracted once into `~/pw/software/containers/` and run from there | `apptainer`/`singularity` on the login node, 1.8 GB for the SIF |
| **Docker** | The official all-in-one image `gitlab/gitlab-ee:19.5.11-ee.0`, as root | Docker on the login node, directly or through `sudo`, 5 GB for the image |

Both need about 4 GB of free RAM for GitLab (8 GB recommended) and keep everything in
the **Run directory**. A run directory belongs to one runtime: Docker writes `config/`,
`data/` and `logs/` as root, Singularity writes everything as you, and each refuses the
other's directory. Under Singularity every file in the run directory is yours, so it
can live on any filesystem (local disk, NFS, Lustre, GPFS) and `rm -rf` removes it.
Hardened login nodes (a STIG image, FIPS mode, no FUSE mount of the SIF) work too, with
notices in the run's log.

## License

| Image | What you get |
|---|---|
| `gitlab/gitlab-ee:<version>-ee.0` (default) | the Free tier without a license; Premium or Ultimate features with one |
| `gitlab/gitlab-ce:<version>-ce.0` | the MIT-licensed Community Edition; takes no license |

Paste a license key (the contents of a `.gitlab-license`: a Premium or Ultimate
subscription, or a trial from GitLab's site) into **GitLab license**. The workflow
applies it once and remembers it in the run directory (`.license-*` markers). Later
runs may leave the field empty; a different key replaces the current one. Sign in with
ACTIVATE and the runners need no license.

## Keeping the data across cluster restarts

On a cloud cluster, attach a persistent disk to the cluster (in the cluster's
definition, or with `pw cluster attach-storage --cluster-uri pw://<user>/<cluster>
--storage-uri pw://<user>/<storage> --mount-point /gitlab`) and point **Run directory**
at a path on it, such as `/gitlab/gitlab`. Under Singularity everything in the run
directory is yours, so any mount point you can write to works. Nothing else has to
survive: the image and the runner tools cached under `~/pw/software` are downloaded
again when they are gone.

The same advice applies to runners added with *Add my runners to a running GitLab*:
their **Runner directory** defaults to `${HOME}/gitlab-runner`, and a re-created
cluster can come back with a fresh home. That loses the runners' tokens: the next
launch needs a new personal access token and registers new runners, and the old ones
sit offline in the project's runner list until deleted there. A runner directory on
the persistent disk, such as `/gitlab/runner-<username>`, relaunches with no token.
The owner's runners need nothing: their files live in the run directory.

After the cluster comes back, GitLab is down and its session shows `stopped` in the
sessions list. Delete that session (`pw endpoints delete <name>`; the workflow refuses
to start while it holds the subdomain), then launch again with the same run directory.
Projects, pipelines, artifacts, accounts and the runners' registration are back in two
to four minutes.

## How your tokens are kept from other users

GitLab's address sits behind the platform's sign-in, which a runner and `git` cannot
pass, so they use ports on a login node's loopback instead. Every user of a node can
connect to a loopback port, and can take one over the moment its owner lets go of it.
So nothing that carries a token connects to such a port directly:

- **In front of GitLab**, the owner's run holds the session's port from its first
  moment to its last and passes connections on only to a GitLab that runs as the
  owner. The session never leads to another user's process, not while GitLab starts
  and not while it is down.
- **In front of your runners**, your run starts a small relay of its own, the
  forwarder. Before it passes a connection on, it checks who holds the port at the
  other end: the GitLab's owner on the GitLab's cluster, yourself on another cluster,
  where that port is your own `pw sessions connect`, the platform's relay to the
  shared session. Anyone else gets nothing, not even the first byte.
- **If a forwarder stops**, what depended on it stops with it: your runners, or the
  GitLab session.

```mermaid
flowchart LR
    runner["Your runners and git<br/>(run as you)"] --> fwd["Your forwarder<br/>checks who holds the port"]
    fwd -- "on the GitLab's cluster" --> front["The owner's forwarder<br/>holds the session's port"]
    fwd -- "on another cluster" --> relay["pw sessions connect<br/>the platform, as you"]
    relay --> front
    front --> gitlab["GitLab"]
```

What stays open: a user of a login node can connect to GitLab's web port there, on the
GitLab's cluster and on yours while your runners run. They arrive as an anonymous
visitor does, at the sign-in page, and need an account or a token for anything else.
