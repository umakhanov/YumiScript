# Steps in when the YumiScript server of the kit does not start on this Mac: the same pages for the phone, with the Perl that is part of macOS (no QR code, the address is typed by hand).
#   perl server.pl FOLDER PORT
use strict; use warnings; use IO::Socket::INET;
my ($folder, $port) = @ARGV;
my $door = IO::Socket::INET->new(LocalAddr => '0.0.0.0', LocalPort => $port, Listen => 20, ReuseAddr => 1) or exit 1;
$SIG{CHLD} = 'IGNORE'; $SIG{PIPE} = 'IGNORE'; $| = 1;
print "ready\n";
while (1) {
    my $c = $door->accept or next;
    my $child = fork; if (!defined $child || $child) { close $c; next }
    alarm 20;
    my $first = <$c> // ''; my $agent = '';
    while (my $line = <$c>) { $line =~ s/\r?\n//; last if $line eq ''; $agent = $1 if $line =~ /^user-agent: (.*)/i }
    my ($name) = $first =~ m{^GET /([a-z0-9]*)[/? ]}; my $body = '';
    my $status = '404 Not Found';
    $name = 'index' if defined $name && $name eq '';
    if (defined $name && $name =~ /^(index|game2d|game3d|app)$/ && open(my $f, '<:raw', "$folder/$name.html")) { local $/; $body = <$f>; $status = '200 OK' }
    if ($status eq '200 OK' && $name eq 'index' && $agent =~ /iPhone OS ([0-9_]+)/) { my $tag = "iOS-$1"; $tag .= "-Safari-$1" if $agent =~ m{Version/([0-9.]+)}; $body =~ s/not-an-iPhone/$tag/g }
    print $c "HTTP/1.1 $status\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: ", length($body), "\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n", $body;
    close $c; exit 0;
}
