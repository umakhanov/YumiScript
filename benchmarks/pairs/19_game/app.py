# A small game: move the square with the arrow keys and collect three coins.
import pygame

pygame.init()
screen = pygame.display.set_mode((400, 230))
font = pygame.font.Font(None, 28)
clock = pygame.time.Clock()
player = pygame.FRect(20, 120, 20, 20)
coins = [pygame.FRect(x, 122, 16, 16) for x in (112, 212, 312)]
score = 0

while not pygame.event.get(pygame.QUIT):
    dt = clock.tick(60) / 1000
    pygame.event.pump()
    keys = pygame.key.get_pressed()
    player.x += (keys[pygame.K_RIGHT] - keys[pygame.K_LEFT]) * 200 * dt
    left = [coin for coin in coins if not player.colliderect(coin)]
    score += len(coins) - len(left)
    coins = left

    screen.fill("white")
    pygame.draw.rect(screen, "#38bdf8", player)
    for coin in coins:
        pygame.draw.ellipse(screen, "#fbbf24", coin)
    message = f"Coins: {score}" if coins else "You won!"
    screen.blit(font.render(message, True, "black"), (10, 5))
    pygame.display.flip()
pygame.quit()
