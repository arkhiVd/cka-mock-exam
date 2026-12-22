FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS base
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get -o Acquire::Retries=4 update && apt-get install --no-install-recommends -y ca-certificates openssh-client vim-tiny nano procps iproute2 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -s /bin/bash candidate
FROM base AS target
RUN apt-get -o Acquire::Retries=4 update && apt-get install --no-install-recommends -y openssh-server && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* && mkdir -p /run/sshd && passwd -d candidate
COPY target.sh /usr/local/bin/start
ENTRYPOINT ["/bin/bash","/usr/local/bin/start"]
FROM base AS desktop
RUN apt-get -o Acquire::Retries=4 update && apt-get -o Acquire::Retries=4 install --no-install-recommends -y xfce4 xfce4-terminal mousepad dbus-x11 xfce4-notifyd fonts-dejavu-core adwaita-icon-theme xfonts-base x11-xserver-utils x11-utils xauth xclip xdotool tigervnc-standalone-server novnc websockify firefox-esr && rm -rf /var/lib/apt/lists/*
COPY firefox-policies.json /usr/lib/firefox-esr/distribution/policies.json
COPY --chown=candidate:candidate helpers.rc /home/candidate/.config/xfce4/helpers.rc
COPY desktop.sh /usr/local/bin/start
COPY command-observer.sh /etc/practice-command-observer.sh
RUN printf '\n. /etc/practice-command-observer.sh\n_practice_observer_enable "$(trap -p DEBUG)"\n' >> /etc/bash.bashrc
ENV HOME=/home/candidate DISPLAY=:1 LANG=C.UTF-8
USER candidate
WORKDIR /home/candidate
ENTRYPOINT ["/bin/bash","/usr/local/bin/start"]
